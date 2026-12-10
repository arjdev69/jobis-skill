from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import cadeia
import comum
import linguagem
import protocolo as modulo_protocolo
import quarentena

CODIGO_OK = 0
CODIGO_VALIDACAO = 1
CODIGO_ENTRADA = 2
CODIGO_DECISAO = 4
CODIGO_ORDEM = 5

STATUS_RASCUNHO = "rascunho"
STATUS_TESE = "tese"
STATUS_SEM_TESE = "sem tese"
STATUS_NAO_INVESTIGAVEL = "não investigável"
STATUS_FINAIS = (STATUS_TESE, STATUS_SEM_TESE, STATUS_NAO_INVESTIGAVEL)
STATUS_VALIDOS = (STATUS_RASCUNHO,) + STATUS_FINAIS
APELIDOS_STATUS = {
    "tese": STATUS_TESE,
    "sem tese": STATUS_SEM_TESE,
    "sem-tese": STATUS_SEM_TESE,
    "sem_tese": STATUS_SEM_TESE,
    "não investigável": STATUS_NAO_INVESTIGAVEL,
    "nao investigavel": STATUS_NAO_INVESTIGAVEL,
    "nao-investigavel": STATUS_NAO_INVESTIGAVEL,
    "nao_investigavel": STATUS_NAO_INVESTIGAVEL,
}

EVENTO_ALVO_PADRAO = "retorno ≥ +100% contra o BTC em 12 meses, líquido de custos"
MOEDA_REFERENCIA = "BTC"
HORIZONTE_MESES = 12
DIAS_REVISAO_PADRAO = 90
IMPACTO_FISCAL = "não calculado"
ROTULO_GATE = "sinal, não prova"
REGRA_REALIZACAO_PADRAO = (
    "Se o cenário otimista se cumprir antes do prazo, reavaliar a tese com um snapshot novo; "
    "não reancorar num múltiplo maior."
)
LACUNA_WASH_TRADING = "volume possivelmente inflado (wash trading): sem fonte gratuita para verificar"
LACUNA_CENARIOS = "cenários não calculados: rode cenarios.py calcular e depois ficha.py cenarios"
LACUNA_PROTOCOLO = "protocolo sem dado no DefiLlama: hack nos últimos 180 dias, rugged e deprecated não verificados (G2)"
MENSAGEM_D5_AUSENTE = "D5 ausente: informe tamanho de ordem e limite de perda (ficha.py config)"
FONTE_INVESTIDOR_CONFIG = "investidor:config/investidor.json"
FONTE_INVESTIDOR_DECISAO = "investidor:ficha.py decisao"
ROTULO_HASH_MARKDOWN = "conteúdo da ficha (sha256, 16 primeiros): "

LIMITE_FONTES = 6
LIMITE_RESUMO = 500
LIMITE_TEXTO = 1000
LIMITE_TESE = 20000
LIMITE_ITENS = 30

DIMENSOES_RUBRICA = ("fundamentos", "tokenomics", "crescimento", "catalisadores", "adocao", "liquidez", "seguranca", "atencao")
NOMES_DIMENSOES = {
    "fundamentos": "Fundamentos",
    "tokenomics": "Tokenomics",
    "crescimento": "Crescimento",
    "catalisadores": "Catalisadores",
    "adocao": "Adoção",
    "liquidez": "Liquidez",
    "seguranca": "Segurança",
    "atencao": "Atenção",
}
NIVEIS_RUBRICA = ("forte", "neutro", "fraco", "sem dado")

CAMPOS_MERCADO = (
    "preco_usd",
    "market_cap_usd",
    "fdv_usd",
    "oferta_circulante",
    "oferta_total",
    "oferta_maxima",
    "volume_24h_usd",
    "liquidez_soma_usd",
    "liquidez_maior_par_usd",
    "idade_dias",
)
CAMPOS_MERCADO_EXTRAS = ("promocao_paga",)
METRICAS_INVALIDACAO = ("preco_usd", "market_cap_usd", "fdv_usd", "liquidez_soma_usd", "liquidez_maior_par_usd", "volume_24h_usd")
OPERADORES = ("<", "<=", ">", ">=")

TIPOS_EVIDENCIA = ("snapshot", "gate", "fonte_primaria", "fonte_secundaria")
TIPOS_EVIDENCIA_PRIMARIA = ("snapshot", "gate", "fonte_primaria")
TIPOS_FONTE_EXTERNA = ("fonte_primaria", "fonte_secundaria")

TIPO_FONTE_PRIMARIA = "fonte_primaria"
CATEGORIA_AUDITORIA = "auditoria"
CATEGORIAS_EVIDENCIA = (CATEGORIA_AUDITORIA,)
TIPOS_PEDIDOS_FONTE = {"primaria": TIPO_FONTE_PRIMARIA, "secundaria": "fonte_secundaria", "auditoria": TIPO_FONTE_PRIMARIA}

CODIGO_NV_HOST_NAO_PERMITIDO = "NV_HOST_NAO_PERMITIDO"
ORIENTACAO_NV_HOST_NAO_PERMITIDO = (
    "NV_HOST_NAO_PERMITIDO é erro de configuração (host fora da allowlist do comando): "
    "corrija a allowlist, colete um snapshot novo e abra outra ficha"
)
NV_SEM_EXPLICACAO_POSSIVEL = ("NV_IDENTIDADE", "NV_LIQUIDEZ", "NV_VENDABILIDADE", "NV_GATE_AUSENTE", CODIGO_NV_HOST_NAO_PERMITIDO)
CODIGO_NV_SOURCIFY = "NV_SOURCIFY"
CODIGO_NV_HONEYPOT_HEURISTICA = "NV_HONEYPOT_HEURISTICA"
NV_EXPLICAVEIS = ("NV_GOPLUS_CAMPOS_NULOS", CODIGO_NV_SOURCIFY, CODIGO_NV_HONEYPOT_HEURISTICA)
NV_EXIGEM_FONTE_PRIMARIA = (CODIGO_NV_SOURCIFY,)
EXIGENCIA_NV_SOURCIFY_SUPORTADA = TIPO_FONTE_PRIMARIA
DICA_NV_SOURCIFY = "NV_SOURCIFY só se explica com {\"texto\", \"evidence_id\"} citando uma evidência fonte_primaria já registrada (ficha.py fonte --tipo primaria); snapshot e gate não servem"

NOME_LISTA_AUDITORES = "auditores.jsonl"
TIPO_REGISTRO_AUDITOR = "auditor"
ACAO_ADICIONAR = "adicionar"
ACAO_REMOVER = "remover"
ACOES_LISTA_AUDITORES = (ACAO_ADICIONAR, ACAO_REMOVER)
COMO_ADICIONAR_AUDITOR = "ficha.py auditores adicionar <dominio> (domínio escolhido pelo investidor)"
CHAVES_CENARIOS_TESE = ("ordem_usd", "slippage_entrada")
OMITIDO_INSTRUCAO = quarentena.OMITIDO_INSTRUCAO
AVISO_FICHA_DIVERGENTE = "ficha.json diverge da cópia congelada; o que vale é congelada.json, que foi registrada no livro. Rode ledger.py verify."
CODIGO_GATE_AUSENTE = "NV_GATE_AUSENTE"
PREFIXO_REQUER_EXPLICACAO = "requer_explicacao:"

CAMPOS_OBRIGATORIOS = (
    "ficha_id",
    "asset_key",
    "identidade",
    "origem_ideia",
    "snapshot",
    "onde_negociavel",
    "mecanismo_valor",
    "gate",
    "explicacoes_gate",
    "contratese",
    "contratese_em",
    "tese",
    "tese_em",
    "catalisadores",
    "cenarios",
    "riscos",
    "lacunas",
    "invalidacoes",
    "regra_realizacao",
    "rubrica",
    "cobertura",
    "evento_alvo",
    "moeda_referencia",
    "horizonte_meses",
    "data_revisao",
    "impacto_fiscal",
    "d5",
    "decisao_investidor",
    "p",
    "status",
    "versao_metodologia",
    "modelo",
    "criada_em",
    "evidencias",
)

CAMPOS_DEFINIVEIS = (
    "mecanismo_valor",
    "catalisadores",
    "riscos",
    "lacunas",
    "invalidacoes",
    "regra_realizacao",
    "rubrica",
    "data_revisao",
    "explicacoes_gate",
    "origem_ideia",
    "modelo",
)
CAMPOS_RESERVADOS = {
    "tese": "a tese só entra por ficha.py tese, depois da contratese",
    "tese_em": "o horário da tese é gravado por ficha.py tese",
    "contratese": "a contratese só entra por contestar.py gravar",
    "contratese_em": "o horário da contratese é gravado por contestar.py gravar",
    "decisao_investidor": "só o investidor decide (ficha.py decisao, com as palavras dele)",
    "p": "a probabilidade é do investidor (ficha.py decisao --p)",
    "status": "use ficha.py status",
    "status_em": "use ficha.py status",
    "status_motivo": "use ficha.py status",
    "snapshot": "números do snapshot vêm só do snapshot.py",
    "identidade": "a identidade vem só do snapshot.py",
    "gate": "o gate vem só do snapshot.py",
    "onde_negociavel": "vem só do snapshot.py",
    "cenarios": "os cenários vêm só do cenarios.py (ficha.py cenarios)",
    "d5": "D5 vem de ficha.py config",
    "cobertura": "a cobertura é calculada",
    "evidencias": "use ficha.py fonte",
    "impacto_fiscal": "fixo: não calculado",
    "evento_alvo": "definido pela metodologia (D3)",
    "moeda_referencia": "definida pela metodologia (D3)",
    "horizonte_meses": "definido pela metodologia (D3)",
    "versao_metodologia": "definida pelo código",
    "criada_em": "gravado na criação",
    "atualizada_em": "gravado a cada alteração",
    "ficha_id": "fixo",
    "asset_key": "fixo",
}
for _campo_numerico in CAMPOS_MERCADO + CAMPOS_MERCADO_EXTRAS + ("maior_par", "pares"):
    CAMPOS_RESERVADOS[_campo_numerico] = "números do snapshot vêm só do snapshot.py"

NOMES_PROVEDORES = {
    "api.dexscreener.com": "DEX Screener",
    "api.coingecko.com": "CoinGecko",
    "api.gopluslabs.io": "GoPlus Security",
    "api.honeypot.is": "Honeypot.is",
    "sourcify.dev": "Sourcify",
    "api.llama.fi": "DefiLlama",
    "api.frankfurter.dev": "Frankfurter (BCE)",
}
HOSTS_RPC = {urlparse(url).hostname for dados in comum.REDES.values() for url in dados["rpcs"]}

_REGEX_FICHA_ID = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_.-]{0,95}$")
_REGEX_DATA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_REGEX_URL = re.compile(r"^https?://\S+$")
_REGEX_PSEUDO_URL = re.compile(r"^(?:https?://|arquivo:|investidor:)\S+$")
_REGEX_TX_HASH = re.compile(r"/tx/0x[0-9a-fA-F]{64}")
_REGEX_HEX64 = re.compile(r"(?<![0-9a-fA-F])((?:0x)?[0-9a-fA-F]{10})[0-9a-fA-F]{54}(?![0-9a-fA-F])")
_REGEX_ROTULO_DOMINIO = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_REGEX_TLD = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")
_REGEX_CONTRATO_ENDERECO = re.compile(r"^0x[0-9a-f]{40}$")
_REGEX_CONTRATO_COMMIT = re.compile(r"^[0-9a-f]{7,40}$")
_FORMATO_UTC = "%Y-%m-%dT%H:%M:%SZ"


class ErroFicha(Exception):
    def __init__(self, codigo: int, mensagem: str):
        super().__init__(mensagem)
        self.codigo = codigo
        self.mensagem = mensagem


def validar_ficha_id(ficha_id: Any) -> str:
    texto = str(ficha_id or "").strip()
    if not _REGEX_FICHA_ID.match(texto) or ".." in texto:
        raise ErroFicha(CODIGO_ENTRADA, "ficha_id inválido: " + (quarentena.texto_tipado(texto) or "vazio"))
    return texto


def pasta_ficha(ficha_id: str) -> Path:
    return comum.garantir_em_dados(comum.raiz_dados() / "fichas" / validar_ficha_id(ficha_id))


def arquivo_da_ficha(ficha_id: str, nome: str) -> Path:
    return comum.garantir_em_dados(pasta_ficha(ficha_id) / nome)


def caminho_investidor() -> Path:
    return comum.garantir_em_dados(comum.raiz_dados() / "config" / "investidor.json")


def formatar_instante(momento: datetime) -> str:
    return momento.astimezone(timezone.utc).strftime(_FORMATO_UTC)


def para_instante(texto: Any) -> Optional[datetime]:
    if not isinstance(texto, str) or not texto.strip():
        return None
    try:
        return comum.para_datetime(texto)
    except ValueError:
        pass
    try:
        convertido = datetime.fromisoformat(texto.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if convertido.tzinfo is None:
        convertido = convertido.replace(tzinfo=timezone.utc)
    return convertido


def instante_valido(texto: Any) -> bool:
    return para_instante(texto) is not None


def anterior(primeiro: Any, segundo: Any) -> bool:
    inicio = para_instante(primeiro)
    fim = para_instante(segundo)
    return inicio is not None and fim is not None and inicio < fim


def data_valida(texto: Any) -> bool:
    if not isinstance(texto, str) or not _REGEX_DATA.match(texto):
        return False
    try:
        datetime.strptime(texto, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def normalizar_instante(texto: Any, campo: str) -> str:
    bruto = str(texto or "").strip()
    if data_valida(bruto):
        return bruto + "T00:00:00Z"
    momento = para_instante(bruto)
    if momento is None:
        raise ErroFicha(CODIGO_ENTRADA, f"{campo}: use AAAA-MM-DDTHH:MM:SSZ (UTC)")
    return formatar_instante(momento)


def somar_horas(instante: str, horas: float) -> str:
    momento = para_instante(instante)
    if momento is None:
        momento = comum.para_datetime(comum.agora_utc())
    return formatar_instante(momento + timedelta(hours=horas))


def eh_valor_rastreavel(registro: Any) -> bool:
    if not isinstance(registro, dict) or comum.eh_sem_dado(registro):
        return False
    if "valor" not in registro or registro.get("valor") is None:
        return False
    return tem_proveniencia(registro)


def tem_proveniencia(registro: Any) -> bool:
    if not isinstance(registro, dict):
        return False
    fonte = registro.get("source_url")
    instante = registro.get("observed_at")
    return isinstance(fonte, str) and bool(fonte.strip()) and isinstance(instante, str) and bool(instante.strip())


def url_aceitavel(texto: Any) -> bool:
    return isinstance(texto, str) and len(texto) <= 500 and bool(_REGEX_PSEUDO_URL.match(texto))


def sem_hashes_de_transacao(texto: str) -> str:
    return _REGEX_TX_HASH.sub("/tx/", texto)


def encurtar_hex64(texto: str) -> str:
    return _REGEX_HEX64.sub(lambda achado: achado.group(1) + "…", texto)


def validar_url(bruto: Any, campo: str = "url") -> str:
    texto = str(bruto or "").strip()
    if len(texto) > 500 or not _REGEX_URL.match(texto):
        raise ErroFicha(CODIGO_ENTRADA, f"{campo}: use uma URL http(s) sem espaços, com até 500 caracteres")
    partes = urlparse(texto)
    if not partes.hostname or partes.username or partes.password:
        raise ErroFicha(CODIGO_ENTRADA, f"{campo}: URL sem host ou com credencial embutida")
    recusar_segredos(sem_hashes_de_transacao(texto), campo)
    return texto


def recusar_segredos(texto: Any, campo: str) -> None:
    tipos = quarentena.procurar_segredos(texto)
    if tipos:
        raise ErroFicha(CODIGO_VALIDACAO, quarentena.mensagem_recusa_segredo(campo, tipos))


def recusar_instrucao(texto: Any, campo: str) -> None:
    if quarentena.parece_instrucao(texto):
        raise ErroFicha(CODIGO_VALIDACAO, f"{campo}: o texto parece instrução e não foi repetido; nada foi gravado")


def texto_do_investidor_checado(bruto: Any, campo: str) -> str:
    texto = unicodedata.normalize("NFC", str(bruto or "")).strip()
    recusar_segredos(texto, campo)
    recusar_instrucao(texto, campo)
    return texto


def normalizar_dominio(bruto: Any) -> Optional[str]:
    if not isinstance(bruto, str):
        return None
    texto = bruto.strip().lower()
    if texto.endswith("."):
        texto = texto[:-1]
    if not texto or len(texto) > 253:
        return None
    rotulos = texto.split(".")
    if len(rotulos) < 2 or not all(_REGEX_ROTULO_DOMINIO.match(rotulo) for rotulo in rotulos):
        return None
    if not _REGEX_TLD.match(rotulos[-1]):
        return None
    return texto


def dominio_do_investidor(bruto: Any) -> str:
    texto = texto_do_investidor_checado(bruto, "domínio")
    dominio = normalizar_dominio(texto)
    if dominio is None:
        raise ErroFicha(CODIGO_ENTRADA, "domínio inválido: use só o nome do host, como auditor-exemplo.org (sem esquema, caminho, porta ou @)")
    return dominio


def host_da_url(endereco: Any) -> Optional[str]:
    if not isinstance(endereco, str):
        return None
    partes = urlparse(endereco)
    if "@" in partes.netloc or partes.username is not None or partes.password is not None:
        return None
    return normalizar_dominio(partes.hostname)


def dominio_coberto(host: Optional[str], dominios: Sequence[str]) -> Optional[str]:
    if host is None:
        return None
    for dominio in sorted(dominios, key=len, reverse=True):
        if host == dominio or host.endswith("." + dominio):
            return dominio
    return None


def normalizar_contrato(bruto: Any) -> Optional[Tuple[str, str]]:
    if not isinstance(bruto, str):
        return None
    texto = bruto.strip().lower()
    if _REGEX_CONTRATO_ENDERECO.match(texto):
        return texto, "endereco"
    if _REGEX_CONTRATO_COMMIT.match(texto):
        return texto, "commit"
    return None


def _objeto_em(origem: Any, *chaves: str) -> dict:
    atual = origem
    for chave in chaves:
        atual = atual.get(chave) if isinstance(atual, dict) else None
    return atual if isinstance(atual, dict) else {}


def enderecos_implantados(dados: dict) -> List[str]:
    enderecos = set()
    try:
        enderecos.add(comum.separar_asset_key(dados.get("asset_key"))[1].lower())
    except ValueError:
        pass
    implementacoes = _objeto_em(dados, "gate", "etapas", "G5", "brutos").get("implementacoes")
    candidatos = [_objeto_em(dados, "gate", "etapas", "G3", "brutos", "proxy").get("implementacao")]
    candidatos += implementacoes if isinstance(implementacoes, list) else []
    for candidato in candidatos:
        if isinstance(candidato, str) and _REGEX_CONTRATO_ENDERECO.match(candidato.strip().lower()):
            enderecos.add(candidato.strip().lower())
    return sorted(enderecos)


def contrato_fora_do_ativo(dados: dict, contrato: Any, contrato_tipo: Any) -> bool:
    return contrato_tipo == "endereco" and contrato not in enderecos_implantados(dados)


def contrato_do_investidor(bruto: Any) -> Tuple[str, str]:
    texto = texto_do_investidor_checado(bruto, "--contrato")
    normalizado = normalizar_contrato(texto)
    if normalizado is None:
        raise ErroFicha(CODIGO_ENTRADA, "--contrato: use o endereço 0x com 40 hex ou o hash de commit com 7 a 40 hex")
    return normalizado


def caminho_lista_auditores() -> Path:
    return comum.garantir_em_dados(comum.raiz_dados() / "config" / NOME_LISTA_AUDITORES)


def registros_lista_auditores() -> List[dict]:
    caminho = caminho_lista_auditores()
    try:
        integra, erros = cadeia.verificar(caminho)
        if not integra:
            raise ErroFicha(CODIGO_VALIDACAO, "lista de auditores corrompida; nada foi lido nem gravado: " + "; ".join(erros[:3]))
        registros = cadeia.ler(caminho)
    except ValueError as erro:
        raise ErroFicha(CODIGO_VALIDACAO, f"lista de auditores ilegível; nada foi lido nem gravado ({type(erro).__name__})")
    return registros


def dominios_da_lista(registros: Sequence[Any], ate_hash: Optional[str] = None) -> Optional[List[str]]:
    dominios: List[str] = []
    for registro in registros:
        if not isinstance(registro, dict):
            return None
        dominio = registro.get("dominio")
        acao = registro.get("acao")
        if registro.get("tipo") != TIPO_REGISTRO_AUDITOR or normalizar_dominio(dominio) != dominio or acao not in ACOES_LISTA_AUDITORES:
            return None
        if acao == ACAO_ADICIONAR and dominio not in dominios:
            dominios.append(dominio)
        elif acao == ACAO_REMOVER and dominio in dominios:
            dominios.remove(dominio)
        if ate_hash is not None and registro.get("hash") == ate_hash:
            return sorted(dominios)
    return sorted(dominios) if ate_hash is None else None


def lista_auditores_atual() -> Tuple[List[str], Optional[dict]]:
    registros = registros_lista_auditores()
    dominios = dominios_da_lista(registros)
    if dominios is None:
        raise ErroFicha(CODIGO_VALIDACAO, "lista de auditores com registro fora do formato; nada foi lido nem gravado")
    return dominios, (registros[-1] if registros else None)


def conferir_protocolo_da_ficha(protocolo: Optional[dict] = None) -> None:
    if protocolo is None:
        try:
            protocolo = modulo_protocolo.carregar()[0]
        except (OSError, ValueError) as erro:
            raise ValueError(f"protocolo de descoberta ilegível ({type(erro).__name__})") from None
    bloco = protocolo.get("ficha") if isinstance(protocolo, dict) else None
    if not isinstance(bloco, dict):
        raise ValueError("protocolo sem o bloco ficha")
    if bloco.get("nv_sourcify_exige_evidencia") != EXIGENCIA_NV_SOURCIFY_SUPORTADA:
        raise ValueError(f"protocolo: ficha.nv_sourcify_exige_evidencia ausente ou diferente de \"{EXIGENCIA_NV_SOURCIFY_SUPORTADA}\", o único valor suportado")
    explicaveis = bloco.get("nv_explicaveis")
    if not isinstance(explicaveis, list) or tuple(explicaveis) != NV_EXPLICAVEIS:
        raise ValueError("protocolo: ficha.nv_explicaveis ausente ou diferente da lista do código (" + ", ".join(NV_EXPLICAVEIS) + ")")


def exigir_protocolo_da_ficha() -> None:
    try:
        conferir_protocolo_da_ficha()
    except ValueError as erro:
        raise ErroFicha(CODIGO_ENTRADA, f"configuração inválida: {erro}")


def texto_curto_tipado(bruto: Any, campo: str) -> Optional[str]:
    if not isinstance(bruto, str):
        return None
    recusar_segredos(bruto, campo)
    limpo = quarentena.texto_tipado(bruto)
    recusar_segredos(limpo, campo)
    return limpo


def texto_curto_emissor(bruto: Any, campo: str, limite: int = 120) -> Optional[str]:
    if not isinstance(bruto, str):
        return None
    recusar_segredos(bruto, campo)
    limpo = quarentena.texto_emissor(bruto, limite)
    recusar_segredos(limpo, campo)
    return limpo


def ocorrencias_formatadas(ocorrencias: List[str]) -> str:
    return ", ".join(f'"{termo}"' for termo in sorted(set(ocorrencias)))


def preparar_texto(bruto: Any, campo: str, limite: int = LIMITE_TEXTO, checar_vocabulario: bool = True) -> Tuple[str, List[str]]:
    if not isinstance(bruto, str):
        raise ErroFicha(CODIGO_ENTRADA, f"{campo}: texto esperado")
    recusar_segredos(bruto, campo)
    texto = unicodedata.normalize("NFC", bruto).strip()
    if len(texto) > limite:
        texto = texto[: max(limite - 1, 1)].rstrip() + "…"
    if checar_vocabulario:
        proibidas = linguagem.ocorrencias_proibidas(texto)
        if proibidas:
            raise ErroFicha(
                CODIGO_VALIDACAO,
                f"{campo}: vocabulário proibido fora de citações ({ocorrencias_formatadas(proibidas)}); nada foi gravado",
            )
    return texto, []


def sanitizar(obj: Any, chave: str = "", profundidade: int = 0) -> Any:
    if profundidade > 12:
        return None
    if isinstance(obj, dict):
        saida: Dict[str, Any] = {}
        for nome_bruto, conteudo in obj.items():
            nome = (quarentena.texto_tipado(str(nome_bruto)) or "")[:48]
            if not nome or nome in quarentena.CAMPOS_PROIBIDOS:
                continue
            saida[nome] = sanitizar(conteudo, nome, profundidade + 1)
        return saida
    if isinstance(obj, (list, tuple)):
        return [sanitizar(item, chave, profundidade + 1) for item in list(obj)[:200]]
    if obj is None or isinstance(obj, bool):
        return obj
    if isinstance(obj, (int, float)):
        return obj if comum.numero(obj) is not None else None
    if isinstance(obj, str):
        if chave.lower().endswith("url"):
            return obj if url_aceitavel(obj) else None
        texto = quarentena.texto_emissor(obj, 160)
        return OMITIDO_INSTRUCAO if quarentena.parece_instrucao(texto) else texto
    return None


def validar_investidor(dados: Any) -> List[str]:
    if not isinstance(dados, dict):
        return ["investidor.json ilegível"]
    erros = []
    ordem = comum.numero(dados.get("ordem_referencia_usd"))
    if ordem is None or ordem <= 0:
        erros.append("ordem_referencia_usd deve ser maior que zero")
    limite = comum.numero(dados.get("limite_perda_pct"))
    if limite is None or not (0 < limite <= 100):
        erros.append("limite_perda_pct deve estar entre 0 (exclusive) e 100")
    espera = dados.get("periodo_espera_horas")
    if not isinstance(espera, int) or isinstance(espera, bool) or espera < 0:
        erros.append("periodo_espera_horas deve ser inteiro maior ou igual a zero")
    custos = dados.get("custos")
    if not isinstance(custos, dict):
        erros.append("custos ausentes")
    else:
        for chave in ("taxa_negociacao_pct", "spread_pct"):
            custo = comum.numero(custos.get(chave))
            if custo is None or custo < 0 or custo > 100:
                erros.append(f"custos.{chave} deve estar entre 0 e 100")
    if not instante_valido(dados.get("registrado_em")):
        erros.append("registrado_em ausente")
    return erros


def ler_investidor() -> Tuple[Optional[dict], List[str]]:
    caminho = caminho_investidor()
    if not caminho.exists():
        return None, []
    try:
        dados = comum.ler_json(caminho)
    except (OSError, ValueError):
        return None, ["investidor.json ilegível"]
    erros = validar_investidor(dados)
    if erros:
        return None, erros
    return dados, []


def bloco_d5(investidor: dict) -> dict:
    registrado_em = investidor["registrado_em"]

    def rastreado(conteudo: Any) -> dict:
        return comum.valor(conteudo, FONTE_INVESTIDOR_CONFIG, registrado_em)

    return {
        "ordem_referencia_usd": rastreado(float(investidor["ordem_referencia_usd"])),
        "limite_perda_pct": rastreado(float(investidor["limite_perda_pct"])),
        "periodo_espera_horas": rastreado(int(investidor["periodo_espera_horas"])),
        "custos": {
            "taxa_negociacao_pct": rastreado(float(investidor["custos"]["taxa_negociacao_pct"])),
            "spread_pct": rastreado(float(investidor["custos"]["spread_pct"])),
        },
        "registrado_em": registrado_em,
    }


def copiar_registro(registro: Any) -> dict:
    if comum.eh_sem_dado(registro):
        motivo = quarentena.texto_emissor(registro.get("motivo"), 120) or "sem dado no snapshot"
        fonte = registro.get("source_url") if url_aceitavel(registro.get("source_url")) else None
        instante = registro.get("observed_at") if instante_valido(registro.get("observed_at")) else None
        return comum.sem_dado(motivo, fonte, instante)
    if eh_valor_rastreavel(registro):
        bruto = registro.get("valor")
        if isinstance(bruto, (int, float)) and not isinstance(bruto, bool):
            conteudo: Any = bruto if comum.numero(bruto) is not None else None
        else:
            conteudo = sanitizar(bruto)
        if conteudo is None:
            return comum.sem_dado("valor não numérico no snapshot")
        fonte = registro["source_url"] if url_aceitavel(registro["source_url"]) else None
        if fonte is None:
            return comum.sem_dado("fonte inválida no snapshot")
        return comum.valor(conteudo, fonte, registro["observed_at"])
    if registro is None:
        return comum.sem_dado("campo nulo no snapshot")
    if isinstance(registro, dict) and registro.get("valor") is None:
        return comum.sem_dado("campo nulo no snapshot")
    return comum.sem_dado("valor sem fonte no snapshot")


def resumo_maior_par(mercado: dict) -> Optional[dict]:
    par = mercado.get("maior_par")
    referencia = mercado.get("liquidez_maior_par_usd")
    if not isinstance(par, dict) or not eh_valor_rastreavel(referencia) or not url_aceitavel(referencia.get("source_url")):
        return None
    return {
        "chain": quarentena.texto_tipado(par.get("chain")),
        "dex_id": quarentena.texto_tipado(par.get("dex_id")),
        "versao": quarentena.texto_tipado(par.get("versao")),
        "endereco_par": quarentena.extrair(par, {"endereco_par": "id_hex"})["endereco_par"],
        "liquidez_conservadora_usd": comum.valor(referencia["valor"], referencia["source_url"], referencia["observed_at"]),
    }


def texto_identidade(bruto: Any) -> Optional[str]:
    return quarentena.texto_emissor_exibicao(bruto)


def copiar_identidade(snapshot: dict, asset_key: str) -> dict:
    origem = snapshot.get("identidade") if isinstance(snapshot.get("identidade"), dict) else {}
    fontes = []
    for fonte in origem.get("fontes") or []:
        if not isinstance(fonte, dict):
            continue
        decimais = comum.numero(fonte.get("decimals"))
        fontes.append(
            {
                "fonte": quarentena.texto_tipado(fonte.get("fonte")),
                "source_url": fonte.get("source_url") if url_aceitavel(fonte.get("source_url")) else None,
                "observed_at": fonte.get("observed_at") if instante_valido(fonte.get("observed_at")) else None,
                "name": texto_identidade(fonte.get("name")),
                "symbol": texto_identidade(fonte.get("symbol")),
                "decimals": int(decimais) if decimais is not None else None,
                "gecko_id": quarentena.texto_tipado(fonte.get("gecko_id")),
            }
        )
    preferidas = sorted(fontes, key=lambda item: 0 if item.get("fonte") == "rpc" else 1)
    nome = next((item["name"] for item in preferidas if item.get("name")), None)
    simbolo = next((item["symbol"] for item in preferidas if item.get("symbol")), None)
    return {
        "asset_key": asset_key,
        "nome": nome,
        "simbolo": simbolo,
        "rotulo_nome_simbolo": quarentena.ROTULO_EMISSOR,
        "confirmada": origem.get("confirmada") is True,
        "fontes": fontes,
        "homonimos": sanitizar(origem.get("homonimos") or []),
        "divergencias": sanitizar(origem.get("divergencias") or []),
    }


def copiar_gate(snapshot: dict) -> dict:
    bruto = snapshot.get("gate")
    if not isinstance(bruto, dict) or bruto.get("veredito") not in ("APROVADO", "VETO", "NAO_VERIFICADO"):
        gate = {
            "veredito": "NAO_VERIFICADO",
            "vetos": [],
            "nao_verificado": [CODIGO_GATE_AUSENTE],
            "rotulos": [],
            "requer_explicacao": [],
            "etapas": {},
        }
    else:
        gate = sanitizar(bruto)
    gate["rotulo"] = ROTULO_GATE
    return gate


def copiar_fontes(snapshot: dict) -> List[dict]:
    fontes = []
    for fonte in snapshot.get("fontes") or []:
        if not isinstance(fonte, dict):
            continue
        endereco = fonte.get("url") or fonte.get("source_url")
        if not url_aceitavel(endereco):
            continue
        fontes.append(
            {
                "source_url": endereco,
                "sha256": quarentena.texto_tipado(fonte.get("sha256")),
                "observed_at": fonte.get("observed_at") if instante_valido(fonte.get("observed_at")) else None,
            }
        )
    return fontes


def registro_cenarios(ficha_id: str) -> Optional[dict]:
    caminho = arquivo_da_ficha(ficha_id, "cenarios.json")
    if not caminho.exists():
        return None
    try:
        bruto = comum.ler_json(caminho)
    except (OSError, ValueError):
        raise ErroFicha(CODIGO_VALIDACAO, "cenarios.json ilegível")
    if not isinstance(bruto, dict):
        raise ErroFicha(CODIGO_VALIDACAO, "cenarios.json ilegível")
    as_of = bruto.get("as_of") if instante_valido(bruto.get("as_of")) else comum.agora_utc()
    return {
        "source_url": f"arquivo:fichas/{ficha_id}/cenarios.json",
        "observed_at": as_of,
        "arquivo_sha256": comum.sha256_arquivo(caminho),
        "dados": sanitizar(bruto),
    }


def primeira_fonte_do_gate(gate: dict) -> Tuple[Optional[str], Optional[str]]:
    etapas = gate.get("etapas") if isinstance(gate.get("etapas"), dict) else {}
    for nome in sorted(etapas):
        etapa = etapas[nome]
        if tem_proveniencia(etapa) and url_aceitavel(etapa.get("source_url")):
            return etapa["source_url"], etapa["observed_at"]
    return None, None


def rubrica_inicial() -> dict:
    return {dimensao: {"nivel": "sem dado", "motivo": "não avaliado", "evidence_id": None} for dimensao in DIMENSOES_RUBRICA}


def montar_ficha(ficha_id: str, snapshot: dict, sha_snapshot: str, investidor: dict, modelo: Optional[str], origem: Optional[str]) -> dict:
    asset_key = comum.asset_key(*comum.separar_asset_key(snapshot.get("asset_key")))
    agora = comum.agora_utc()
    as_of = snapshot.get("as_of") if instante_valido(snapshot.get("as_of")) else agora
    mercado_bruto = snapshot.get("mercado") if isinstance(snapshot.get("mercado"), dict) else {}
    mercado = {campo: copiar_registro(mercado_bruto.get(campo)) for campo in CAMPOS_MERCADO + CAMPOS_MERCADO_EXTRAS}
    fontes = copiar_fontes(snapshot)
    gate = copiar_gate(snapshot)
    origem_texto = origem if origem is not None else snapshot.get("origem_ideia")
    origem_ideia = texto_curto_emissor(origem_texto, "--origem" if origem is not None else "origem_ideia do snapshot") or "não informada"
    modelo_limpo = texto_curto_tipado(modelo, "--modelo") if modelo else None
    fonte_snapshot = fontes[0]["source_url"] if fontes else f"arquivo:fichas/{ficha_id}/snapshot.json"
    fonte_gate, observado_gate = primeira_fonte_do_gate(gate)
    veredito = gate.get("veredito")
    evidencias = [
        {
            "id": "E1",
            "tipo": "snapshot",
            "source_url": fonte_snapshot,
            "observed_at": as_of,
            "resumo": f"snapshot de identidade e mercado ({len(fontes)} fontes consultadas)",
            "arquivo": f"fichas/{ficha_id}/snapshot.json",
            "arquivo_sha256": sha_snapshot,
        },
        {
            "id": "E2",
            "tipo": "gate",
            "source_url": fonte_gate or f"arquivo:fichas/{ficha_id}/snapshot.json",
            "observed_at": observado_gate or (gate.get("observed_at") if instante_valido(gate.get("observed_at")) else as_of),
            "resumo": f"gate de segurança: veredito {veredito} ({ROTULO_GATE})",
        },
    ]
    criada = comum.para_datetime(agora)
    ficha = {
        "ficha_id": ficha_id,
        "asset_key": asset_key,
        "identidade": copiar_identidade(snapshot, asset_key),
        "origem_ideia": origem_ideia,
        "snapshot": {
            "as_of": as_of,
            "arquivo_sha256": sha_snapshot,
            "mercado": mercado,
            "maior_par": resumo_maior_par(mercado_bruto),
            "fontes": fontes,
        },
        "onde_negociavel": sanitizar(snapshot.get("onde_negociavel")) if isinstance(snapshot.get("onde_negociavel"), dict) else comum.sem_dado("onde negociável ausente no snapshot"),
        "mecanismo_valor": None,
        "gate": gate,
        "explicacoes_gate": {},
        "contratese": None,
        "contratese_em": None,
        "tese": None,
        "tese_em": None,
        "catalisadores": [],
        "cenarios": registro_cenarios(ficha_id),
        "riscos": [],
        "lacunas": [],
        "invalidacoes": [],
        "regra_realizacao": REGRA_REALIZACAO_PADRAO,
        "rubrica": rubrica_inicial(),
        "cobertura": {},
        "evento_alvo": EVENTO_ALVO_PADRAO,
        "moeda_referencia": MOEDA_REFERENCIA,
        "horizonte_meses": HORIZONTE_MESES,
        "data_revisao": (criada + timedelta(days=DIAS_REVISAO_PADRAO)).strftime("%Y-%m-%d"),
        "impacto_fiscal": IMPACTO_FISCAL,
        "d5": bloco_d5(investidor),
        "decisao_investidor": None,
        "p": None,
        "status": STATUS_RASCUNHO,
        "status_em": None,
        "status_motivo": None,
        "versao_metodologia": comum.VERSAO_METODOLOGIA,
        "modelo": modelo_limpo,
        "criada_em": agora,
        "atualizada_em": agora,
        "evidencias": evidencias,
    }
    atualizar_derivados(ficha)
    return ficha


def evidencia(dados: dict, evidence_id: Any) -> Optional[dict]:
    for item in dados.get("evidencias") or []:
        if isinstance(item, dict) and item.get("id") == evidence_id:
            return item
    return None


def estado_por_evidencia(dados: dict, evidence_id: Any) -> str:
    item = evidencia(dados, evidence_id)
    if item is None:
        return "sem_fonte"
    if item.get("tipo") in TIPOS_EVIDENCIA_PRIMARIA:
        return "fonte_primaria"
    if item.get("tipo") == "fonte_secundaria":
        return "fonte_secundaria"
    return "sem_fonte"


def calcular_cobertura(dados: dict) -> dict:
    itens = []
    identidade = dados.get("identidade") or {}
    confirmada = identidade.get("confirmada") is True
    tem_on_chain = any(
        isinstance(fonte, dict) and fonte.get("fonte") == "rpc" and fonte.get("source_url") for fonte in identidade.get("fontes") or []
    )
    if confirmada and tem_on_chain:
        estado = "fonte_primaria"
    elif confirmada:
        estado = "sem_fonte"
    else:
        estado = "sem_dado"
    itens.append({"campo": "identidade", "estado": estado})
    mercado = (dados.get("snapshot") or {}).get("mercado") or {}
    for campo in CAMPOS_MERCADO:
        itens.append({"campo": f"snapshot.{campo}", "estado": "fonte_primaria" if eh_valor_rastreavel(mercado.get(campo)) else "sem_dado"})
    veredito = (dados.get("gate") or {}).get("veredito")
    itens.append({"campo": "gate", "estado": "fonte_primaria" if veredito in ("APROVADO", "VETO") else "sem_dado"})
    mecanismo = dados.get("mecanismo_valor")
    if isinstance(mecanismo, dict) and mecanismo.get("texto"):
        estado = estado_por_evidencia(dados, mecanismo.get("evidence_id"))
    else:
        estado = "sem_dado"
    itens.append({"campo": "mecanismo_valor", "estado": estado})
    catalisadores = [item for item in dados.get("catalisadores") or [] if isinstance(item, dict)]
    if not catalisadores:
        estado = "sem_dado"
    else:
        estados = {estado_por_evidencia(dados, item.get("evidence_id")) for item in catalisadores}
        if "fonte_primaria" in estados:
            estado = "fonte_primaria"
        elif "fonte_secundaria" in estados:
            estado = "fonte_secundaria"
        else:
            estado = "sem_fonte"
    itens.append({"campo": "catalisadores", "estado": estado})
    rubrica = dados.get("rubrica") or {}
    for dimensao in DIMENSOES_RUBRICA:
        item = rubrica.get(dimensao) if isinstance(rubrica.get(dimensao), dict) else {}
        if item.get("nivel") in (None, "sem dado"):
            estado = "sem_dado"
        else:
            estado = estado_por_evidencia(dados, item.get("evidence_id"))
        itens.append({"campo": f"rubrica.{dimensao}", "estado": estado})
    com_primaria = sum(1 for item in itens if item["estado"] == "fonte_primaria")
    total = len(itens)
    return {
        "com_fonte_primaria": com_primaria,
        "obrigatorios": total,
        "texto": f"{com_primaria} de {total} campos obrigatórios com fonte primária",
        "sem_dado": [item["campo"] for item in itens if item["estado"] == "sem_dado"],
        "itens": itens,
    }


def lacunas_automaticas(dados: dict) -> List[dict]:
    lacunas = []
    mercado = (dados.get("snapshot") or {}).get("mercado") or {}
    for campo in (dados.get("cobertura") or {}).get("sem_dado") or []:
        motivo = None
        if campo.startswith("snapshot."):
            registro = mercado.get(campo.split(".", 1)[1])
            if isinstance(registro, dict):
                motivo = registro.get("motivo")
        texto = f"sem dado: {campo}" + (f" ({motivo})" if motivo else "")
        lacunas.append({"texto": texto, "origem": "automatica"})
    if dados.get("cenarios") is None:
        lacunas.append({"texto": LACUNA_CENARIOS, "origem": "automatica"})
    if "protocolo_sem_dado_defillama" in codigos_do_gate(dados.get("gate") or {}, ("rotulos",)):
        lacunas.append({"texto": LACUNA_PROTOCOLO, "origem": "automatica"})
    lacunas.append({"texto": LACUNA_WASH_TRADING, "origem": "automatica"})
    return lacunas


def atualizar_derivados(dados: dict) -> None:
    dados["cobertura"] = calcular_cobertura(dados)
    investigacao = [item for item in dados.get("lacunas") or [] if isinstance(item, dict) and item.get("origem") == "investigacao"]
    dados["lacunas"] = lacunas_automaticas(dados) + investigacao


def codigo_de(item: Any) -> Optional[str]:
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for chave in ("codigo", "code", "rotulo"):
            if isinstance(item.get(chave), str):
                return item[chave]
    return None


def codigos_do_gate(gate: dict, listas: Sequence[str] = ("vetos", "requer_explicacao", "nao_verificado")) -> List[str]:
    codigos: List[str] = []
    for chave in listas:
        for item in gate.get(chave) or []:
            codigo = codigo_de(item)
            if codigo and codigo not in codigos:
                codigos.append(codigo)
    return codigos


def codigo_base(codigo: str) -> str:
    return codigo[len(PREFIXO_REQUER_EXPLICACAO) :] if codigo.startswith(PREFIXO_REQUER_EXPLICACAO) else codigo


def variantes_do_codigo(codigo: str) -> List[str]:
    base = codigo_base(codigo)
    return [codigo, base, PREFIXO_REQUER_EXPLICACAO + base]


def exige_fonte_primaria(codigo: Any) -> bool:
    return isinstance(codigo, str) and codigo_base(codigo) in NV_EXIGEM_FONTE_PRIMARIA


def texto_da_explicacao(conteudo: Any) -> str:
    if isinstance(conteudo, dict):
        conteudo = conteudo.get("texto")
    return conteudo.strip() if isinstance(conteudo, str) else ""


def evidencia_da_explicacao(conteudo: Any) -> Optional[str]:
    if isinstance(conteudo, dict) and isinstance(conteudo.get("evidence_id"), str) and conteudo.get("evidence_id"):
        return conteudo["evidence_id"]
    return None


def cita_fonte_primaria(dados: dict, conteudo: Any) -> bool:
    item = evidencia(dados, evidencia_da_explicacao(conteudo))
    return isinstance(item, dict) and item.get("tipo") == TIPO_FONTE_PRIMARIA


def explicacao_valida(dados: dict, codigo: str, conteudo: Any) -> bool:
    if not texto_da_explicacao(conteudo):
        return False
    return not exige_fonte_primaria(codigo) or cita_fonte_primaria(dados, conteudo)


def explicacoes_sem_fonte_primaria(dados: dict) -> List[str]:
    explicacoes = dados.get("explicacoes_gate") if isinstance(dados.get("explicacoes_gate"), dict) else {}
    return sorted(codigo for codigo, conteudo in explicacoes.items() if exige_fonte_primaria(codigo) and not cita_fonte_primaria(dados, conteudo))


def codigos_criticos(gate: dict) -> List[str]:
    codigos = codigos_do_gate(gate)
    vistos = {variante for codigo in codigos for variante in variantes_do_codigo(codigo)}
    for rotulo in codigos_do_gate(gate, ("rotulos",)):
        if rotulo.startswith(PREFIXO_REQUER_EXPLICACAO) and rotulo not in vistos:
            codigos.append(rotulo)
            vistos.update(variantes_do_codigo(rotulo))
    return codigos


def pendencias_gate(dados: dict) -> List[str]:
    gate = dados.get("gate") or {}
    explicacoes = dados.get("explicacoes_gate") if isinstance(dados.get("explicacoes_gate"), dict) else {}
    return [
        codigo
        for codigo in codigos_criticos(gate)
        if not any(explicacao_valida(dados, variante, explicacoes.get(variante)) for variante in variantes_do_codigo(codigo))
    ]


def descrever_pendencias(pendentes: List[str]) -> str:
    texto = ", ".join(pendentes)
    if any(exige_fonte_primaria(codigo) for codigo in pendentes):
        texto += f" ({DICA_NV_SOURCIFY})"
    return texto


def sourcify_respondeu(gate: dict) -> bool:
    etapas = gate.get("etapas") if isinstance(gate.get("etapas"), dict) else {}
    etapa = etapas.get("G5") if isinstance(etapas.get("G5"), dict) else {}
    brutos = etapa.get("brutos") if isinstance(etapa.get("brutos"), dict) else {}
    status_http = brutos.get("status_http")
    if brutos.get("erro") or not isinstance(status_http, int) or isinstance(status_http, bool):
        return False
    if status_http == 404:
        return True
    return status_http == 200 and isinstance(brutos.get("implementacoes"), list)


def nv_explicavel(codigo: str, gate: dict) -> bool:
    if codigo not in NV_EXPLICAVEIS:
        return False
    return codigo != CODIGO_NV_SOURCIFY or sourcify_respondeu(gate)


def checagens_que_nao_rodaram(gate: dict) -> List[str]:
    return [
        codigo
        for codigo in codigos_do_gate(gate, ("nao_verificado",))
        if codigo not in NV_SEM_EXPLICACAO_POSSIVEL and not nv_explicavel(codigo, gate)
    ]


def cenarios_para_tese(dados: dict) -> bool:
    registro = dados.get("cenarios")
    conteudo = registro.get("dados") if isinstance(registro, dict) else None
    return isinstance(conteudo, dict) and all(chave in conteudo for chave in CHAVES_CENARIOS_TESE)


def mecanismo_preenchido(dados: dict) -> bool:
    mecanismo = dados.get("mecanismo_valor")
    return isinstance(mecanismo, dict) and bool(texto_da_explicacao(mecanismo))


def riscos_preenchidos(dados: dict) -> List[dict]:
    riscos = dados.get("riscos") if isinstance(dados.get("riscos"), list) else []
    return [item for item in riscos if isinstance(item, dict) and texto_da_explicacao(item)]


def catalisadores_com_data(dados: dict) -> List[dict]:
    catalisadores = dados.get("catalisadores") if isinstance(dados.get("catalisadores"), list) else []
    return [item for item in catalisadores if isinstance(item, dict) and texto_da_explicacao(item) and data_valida(item.get("data"))]


def conteudo_minimo_faltante(dados: dict) -> List[str]:
    identificador = dados.get("ficha_id") or "<id>"
    faltas = []
    if not mecanismo_preenchido(dados):
        faltas.append(f"mecanismo de captura de valor ausente (ficha.py definir {identificador} mecanismo_valor arquivo.json)")
    if not riscos_preenchidos(dados):
        faltas.append(f"nenhum risco registrado (ficha.py definir {identificador} riscos arquivo.json)")
    if not catalisadores_com_data(dados):
        faltas.append(f"nenhum catalisador com data válida AAAA-MM-DD (ficha.py definir {identificador} catalisadores arquivo.json)")
    return faltas


def orientacoes_de_configuracao(codigos: Sequence[str]) -> List[str]:
    return [ORIENTACAO_NV_HOST_NAO_PERMITIDO] if CODIGO_NV_HOST_NAO_PERMITIDO in codigos else []


def requisitos_tese_faltantes(dados: dict) -> List[str]:
    faltas = []
    if (dados.get("identidade") or {}).get("confirmada") is not True:
        faltas.append("identidade não confirmada em 2 fontes independentes")
    mercado = (dados.get("snapshot") or {}).get("mercado") or {}
    if not (eh_valor_rastreavel(mercado.get("liquidez_soma_usd")) and eh_valor_rastreavel(mercado.get("liquidez_maior_par_usd"))):
        faltas.append("liquidez não verificada (sem dado no snapshot)")
    if not any(isinstance(item, dict) and item.get("tipo") == "fonte_primaria" for item in dados.get("evidencias") or []):
        faltas.append("nenhuma evidência do tipo fonte_primaria (ficha.py fonte --tipo primaria)")
    gate = dados.get("gate") or {}
    veredito = gate.get("veredito")
    if veredito == "VETO":
        faltas.append("gate com VETO")
    elif veredito == "NAO_VERIFICADO":
        sem_saida = [codigo for codigo in codigos_do_gate(gate, ("nao_verificado",)) if codigo in NV_SEM_EXPLICACAO_POSSIVEL]
        if sem_saida:
            faltas.append("gate NAO_VERIFICADO em item que explicação não resolve: " + ", ".join(sem_saida))
        faltas += orientacoes_de_configuracao(sem_saida)
    elif veredito != "APROVADO":
        faltas.append("gate sem veredito")
    nao_rodaram = checagens_que_nao_rodaram(gate)
    if nao_rodaram:
        faltas.append("checagem não rodou (" + ", ".join(nao_rodaram) + "): colete um snapshot novo e abra outra ficha; explicação não resolve")
    pendentes = pendencias_gate(dados)
    if pendentes:
        faltas.append("flag do gate sem explicação: " + descrever_pendencias(pendentes))
    if not dados.get("contratese") or not dados.get("contratese_em"):
        faltas.append("contratese ausente")
    if not dados.get("tese") or not dados.get("tese_em"):
        faltas.append("tese ausente")
    elif dados.get("contratese_em") and not anterior(dados.get("contratese_em"), dados.get("tese_em")):
        faltas.append("contratese_em deve ser anterior a tese_em")
    if not dados.get("invalidacoes"):
        faltas.append("nenhuma condição de invalidação (ficha.py definir <id> invalidacoes arquivo.json)")
    if not cenarios_para_tese(dados):
        identificador = dados.get("ficha_id") or "<id>"
        faltas.append(
            f"cenários ausentes (ordem simulada e slippage): rode cenarios.py calcular --ficha {identificador} e depois ficha.py cenarios {identificador}"
        )
    faltas += conteudo_minimo_faltante(dados)
    return faltas


def avaliar_status(dados: dict, pedido: str) -> Tuple[Optional[str], List[str]]:
    if pedido not in STATUS_FINAIS:
        raise ErroFicha(CODIGO_ENTRADA, "status fora da lista: tese, sem tese, não investigável")
    if pedido == STATUS_NAO_INVESTIGAVEL:
        return STATUS_NAO_INVESTIGAVEL, []
    pendentes = pendencias_gate(dados)
    if pendentes:
        return STATUS_NAO_INVESTIGAVEL, ["flag crítica do gate sem explicação: " + descrever_pendencias(pendentes)] + orientacoes_de_configuracao(pendentes)
    if pedido == STATUS_TESE:
        faltas = requisitos_tese_faltantes(dados)
        if faltas:
            return None, faltas
    return pedido, []


def normalizar_status(bruto: str) -> str:
    texto = unicodedata.normalize("NFC", str(bruto or "")).strip().lower()
    if texto not in APELIDOS_STATUS:
        raise ErroFicha(CODIGO_ENTRADA, "status fora da lista: tese, \"sem tese\", \"não investigável\"")
    return APELIDOS_STATUS[texto]


def hash_conteudo(dados: dict) -> str:
    return comum.sha256_texto(comum.json_canonico(dados))[:16]


def carregar_ficha(ficha_id: str) -> dict:
    caminho = arquivo_da_ficha(ficha_id, "ficha.json")
    if not caminho.exists():
        raise ErroFicha(CODIGO_ENTRADA, f"ficha {ficha_id} não encontrada (rode ficha.py iniciar)")
    try:
        dados = comum.ler_json(caminho)
    except (OSError, ValueError):
        raise ErroFicha(CODIGO_VALIDACAO, "ficha.json ilegível")
    if not isinstance(dados, dict):
        raise ErroFicha(CODIGO_VALIDACAO, "ficha.json ilegível")
    return dados


def esta_congelada(ficha_id: str) -> bool:
    return arquivo_da_ficha(ficha_id, "congelada.json").exists()


def carregar_para_leitura(ficha_id: str) -> Tuple[dict, bool]:
    if not esta_congelada(ficha_id):
        return carregar_ficha(ficha_id), False
    caminho_congelada = arquivo_da_ficha(ficha_id, "congelada.json")
    try:
        conteudo = caminho_congelada.read_bytes()
        dados = comum.ler_json(caminho_congelada)
    except (OSError, ValueError):
        raise ErroFicha(CODIGO_VALIDACAO, "congelada.json ilegível; rode ledger.py verify")
    if not isinstance(dados, dict):
        raise ErroFicha(CODIGO_VALIDACAO, "congelada.json ilegível; rode ledger.py verify")
    caminho_ficha = arquivo_da_ficha(ficha_id, "ficha.json")
    divergente = not caminho_ficha.exists() or caminho_ficha.read_bytes() != conteudo
    return dados, divergente


def exigir_editavel(ficha_id: str) -> None:
    if esta_congelada(ficha_id):
        raise ErroFicha(CODIGO_ORDEM, "ficha já registrada no livro; nada muda nela. Correção só por ledger.py corrigir")


def gravar_texto(caminho: Path, texto: str) -> Path:
    destino = comum.garantir_em_dados(caminho)
    destino.parent.mkdir(parents=True, exist_ok=True)
    descritor, temporario = tempfile.mkstemp(dir=str(destino.parent), prefix=".tmp-", suffix=destino.suffix)
    with os.fdopen(descritor, "w", encoding="utf-8") as saida:
        saida.write(texto)
    os.replace(temporario, destino)
    return destino


def escrever_markdown(ficha_id: str, dados: dict) -> Path:
    return gravar_texto(comum.caminho_dados("fichas", ficha_id, "ficha.md"), renderizar_markdown(dados))


def salvar_ficha(ficha_id: str, dados: dict) -> dict:
    atualizar_derivados(dados)
    dados["atualizada_em"] = comum.agora_utc()
    caminho = comum.gravar_json(comum.caminho_dados("fichas", ficha_id, "ficha.json"), dados)
    recarregada = comum.ler_json(caminho)
    escrever_markdown(ficha_id, recarregada)
    return recarregada


def formatar_numero(conteudo: Any) -> str:
    if conteudo is None:
        return "sem dado"
    if isinstance(conteudo, bool):
        return "sim" if conteudo else "não"
    if isinstance(conteudo, int):
        return f"{conteudo:,}"
    if isinstance(conteudo, float):
        if conteudo == 0:
            return "0"
        if conteudo.is_integer() and abs(conteudo) < 1e15:
            return f"{int(conteudo):,}"
        if abs(conteudo) >= 1:
            return f"{conteudo:,.2f}"
        return f"{conteudo:.10f}".rstrip("0").rstrip(".")
    if isinstance(conteudo, (list, dict)):
        return codigo_inline(encurtar_hex64(comum.json_canonico(conteudo))[:200])
    return celula(str(conteudo))


def formatar_registro(registro: Any) -> str:
    if registro is None:
        return "sem dado"
    if comum.eh_sem_dado(registro):
        return f"sem dado ({celula(str(registro.get('motivo') or 'sem motivo'))})"
    if isinstance(registro, dict) and "valor" in registro:
        return formatar_numero(registro.get("valor"))
    return formatar_numero(registro)


def rotulo_fonte(fonte: Any) -> str:
    if not isinstance(fonte, str) or not fonte:
        return "sem fonte"
    if fonte.startswith(("http://", "https://")):
        return urlparse(fonte).hostname or "sem fonte"
    return fonte.split(":", 1)[0]


def formatar_preco_usd(registro: Any) -> str:
    if comum.eh_sem_dado(registro):
        return f"sem dado ({celula(registro.get('motivo') or 'sem motivo')})"
    if not eh_valor_rastreavel(registro):
        return "sem dado (preço sem fonte rastreável)"
    valor_preco = comum.numero(registro.get("valor"))
    if valor_preco is None:
        return "sem dado (preço sem valor numérico)"
    return f"US$ {valor_preco:.10g} ({celula(rotulo_fonte(registro.get('source_url')))}, {celula(registro.get('observed_at') or 'sem data')})"


def celula(texto: Any) -> str:
    return str(texto).replace("|", "/").replace("\r", " ").replace("\n", " ").strip()


def codigo_inline(texto: Any) -> str:
    if texto is None or str(texto).strip() == "":
        return "sem dado"
    return "`" + str(texto).replace("`", "'").replace("\n", " ") + "`"


def linhas_citadas(texto: Any) -> List[str]:
    conteudo = str(texto or "").replace("\r", "")
    return ["> " + linha for linha in conteudo.split("\n")] or ["> "]


def provedores_usados(dados: Any) -> List[str]:
    hosts = set()

    def caminhar(obj: Any, chave: str = "") -> None:
        if isinstance(obj, dict):
            for nome, conteudo in obj.items():
                caminhar(conteudo, str(nome))
        elif isinstance(obj, list):
            for item in obj:
                caminhar(item, chave)
        elif isinstance(obj, str) and chave.lower().endswith("url") and obj.startswith(("http://", "https://")):
            host = urlparse(obj).hostname
            if host:
                hosts.add(host)

    caminhar({chave: conteudo for chave, conteudo in dados.items() if chave != "evidencias"} if isinstance(dados, dict) else dados)
    nomes = set()
    for host in hosts:
        if host in NOMES_PROVEDORES:
            nomes.add(NOMES_PROVEDORES[host])
        elif host in HOSTS_RPC:
            nomes.add(f"RPC público ({host})")
    return sorted(nomes)


def secao_cenarios(dados: dict) -> List[str]:
    linhas = ["## Cenários condicionais", ""]
    registro = dados.get("cenarios")
    if not isinstance(registro, dict):
        linhas += ["Cenários não calculados (cenarios.py calcular e depois ficha.py cenarios).", ""]
        return linhas
    conteudo = registro.get("dados") if isinstance(registro.get("dados"), dict) else {}
    linhas.append(f"- Calculados em: {registro.get('observed_at')} (fonte: {codigo_inline(registro.get('source_url'))})")
    linhas.append(f"- Ordem simulada (USD): {formatar_registro(conteudo.get('ordem_usd'))}")
    for chave, rotulo in (("slippage_entrada", "Slippage de entrada"), ("slippage_saida", "Slippage de saída")):
        slip = conteudo.get(chave)
        if isinstance(slip, dict) and not comum.eh_sem_dado(slip):
            linhas.append(f"- {rotulo}: {formatar_registro(slip.get('impacto_pct'))}% ({celula(slip.get('metodo') or 'método não informado')})")
        else:
            linhas.append(f"- {rotulo}: {formatar_registro(slip)}")
    cambio = conteudo.get("cambio")
    if isinstance(cambio, dict) and not comum.eh_sem_dado(cambio):
        linhas.append(
            f"- Câmbio USD/BRL: {formatar_registro(cambio.get('usd_brl'))} (data pedida {cambio.get('data_pedida') or 'sem dado'}, data efetiva {cambio.get('data_efetiva') or 'sem dado'})"
        )
    else:
        linhas.append("- Câmbio: não usado")
    linhas.append("")
    linhas.append("| Múltiplo | Preço no cenário | Market cap no cenário | FDV no cenário | Bruto (USD) | Após custos (USD) | Após IR | Taxa-base |")
    linhas.append("|---|---|---|---|---|---|---|---|")
    for linha in conteudo.get("linhas") or []:
        if not isinstance(linha, dict):
            continue
        taxa = linha.get("taxa_base")
        if isinstance(taxa, dict):
            taxa_texto = f"{formatar_registro(taxa.get('fracao'))} ({codigo_inline(taxa.get('fonte') or taxa.get('source_url'))})"
        else:
            taxa_texto = celula(taxa or "taxa-base não disponível")
        linhas.append(
            "| "
            + " | ".join(
                [
                    f"{formatar_registro(linha.get('multiplo'))}x",
                    formatar_registro(linha.get("preco_alvo")),
                    formatar_registro(linha.get("market_cap_alvo")),
                    formatar_registro(linha.get("fdv_alvo")),
                    formatar_registro(linha.get("bruto_usd")),
                    formatar_registro(linha.get("apos_custos_usd")),
                    celula(linha.get("apos_ir") or "não calculado"),
                    taxa_texto,
                ]
            )
            + " |"
        )
    ocultos = [item for item in conteudo.get("ocultos") or [] if isinstance(item, dict)]
    if ocultos:
        linhas.append("")
        for item in ocultos:
            linhas.append(f"- {formatar_registro(item.get('multiplo'))}x oculto: {celula(item.get('motivo') or 'taxa-base não disponível')}")
    linhas.append("")
    linhas.append("Cenários são hipóteses condicionais, não promessas. Após IR: não calculado.")
    linhas.append("")
    return linhas


def secao_gate(dados: dict) -> List[str]:
    gate = dados.get("gate") or {}
    explicacoes = dados.get("explicacoes_gate") if isinstance(dados.get("explicacoes_gate"), dict) else {}
    linhas = [f"## Gate de segurança ({ROTULO_GATE})", ""]
    linhas.append(f"- Veredito: **{celula(gate.get('veredito'))}** — {ROTULO_GATE}")
    for chave, rotulo in (("vetos", "Vetos"), ("nao_verificado", "Não verificado"), ("requer_explicacao", "Requer explicação"), ("rotulos", "Rótulos")):
        codigos = [codigo_de(item) for item in gate.get(chave) or []]
        codigos = [codigo for codigo in codigos if codigo]
        linhas.append(f"- {rotulo}: " + (", ".join(codigo_inline(codigo) for codigo in codigos) if codigos else "nenhum"))
    pendentes = pendencias_gate(dados)
    linhas.append("- Pendências sem explicação: " + (", ".join(codigo_inline(codigo) for codigo in pendentes) if pendentes else "nenhuma"))
    for codigo in sorted(explicacoes):
        citada = evidencia_da_explicacao(explicacoes[codigo])
        linhas.append(
            f"- Explicação de {codigo_inline(codigo)}: {celula(texto_da_explicacao(explicacoes[codigo]) or 'sem texto')}"
            + (f" (evidência {celula(citada)})" if citada else "")
        )
    etapas = gate.get("etapas") if isinstance(gate.get("etapas"), dict) else {}
    if etapas:
        linhas += ["", "| Etapa | Estado | Valores brutos | Fonte | Observado em |", "|---|---|---|---|---|"]
        for nome in sorted(etapas):
            etapa = etapas[nome] if isinstance(etapas[nome], dict) else {}
            brutos = etapa.get("brutos")
            brutos_texto = codigo_inline(encurtar_hex64(comum.json_canonico(brutos_para_exibir(brutos)))[:300]) if brutos else "nenhum"
            linhas.append(
                f"| {celula(nome)} | {celula(etapa.get('estado') or 'sem dado')} | {brutos_texto} | {codigo_inline(etapa.get('source_url'))} | {celula(etapa.get('observed_at') or 'sem dado')} |"
            )
    linhas.append("")
    return linhas


def brutos_para_exibir(brutos: Any) -> Any:
    if eh_valor_rastreavel(brutos):
        return brutos["valor"]
    if isinstance(brutos, dict):
        return {chave: brutos_para_exibir(conteudo) for chave, conteudo in brutos.items()}
    if isinstance(brutos, list):
        return [brutos_para_exibir(item) for item in brutos]
    return brutos


def detalhe_auditoria(item: Any) -> str:
    if not isinstance(item, dict) or item.get("categoria") != CATEGORIA_AUDITORIA:
        return ""
    versao = item.get("lista_auditores_hash")
    versao_curta = versao[:16] if isinstance(versao, str) else None
    return (
        f"; auditoria do contrato {codigo_inline(item.get('contrato'))} publicada no domínio do auditor {codigo_inline(item.get('dominio_auditor'))}"
        f" (lista de auditores no registro {formatar_numero(item.get('lista_auditores_seq'))}, versão {codigo_inline(versao_curta)})"
    )


def renderizar_markdown(dados: dict) -> str:
    identidade = dados.get("identidade") or {}
    cobertura = dados.get("cobertura") or {}
    linhas = [f"# Ficha {dados.get('ficha_id')}", ""]
    linhas.append(f"- Ativo: {codigo_inline(dados.get('asset_key'))}")
    linhas.append(f"- Nome ({quarentena.ROTULO_EMISSOR}): {codigo_inline(identidade.get('nome'))}")
    linhas.append(f"- Símbolo ({quarentena.ROTULO_EMISSOR}): {codigo_inline(identidade.get('simbolo'))}")
    linhas.append(f"- Status: **{dados.get('status')}**" + (f" (motivo: {celula(dados.get('status_motivo'))})" if dados.get("status_motivo") else ""))
    linhas.append(f"- Cobertura: {cobertura.get('texto', 'sem dado')}")
    linhas.append(f"- {linguagem.AVISO_PADRAO}")
    linhas.append("")
    linhas += ["## Identidade", ""]
    linhas.append(f"- Confirmada em 2 fontes independentes: {'sim' if identidade.get('confirmada') else 'não'}")
    for fonte in identidade.get("fontes") or []:
        linhas.append(
            f"- {celula(fonte.get('fonte'))}: nome {codigo_inline(fonte.get('name'))}, símbolo {codigo_inline(fonte.get('symbol'))} ({quarentena.ROTULO_EMISSOR}), decimais {formatar_numero(fonte.get('decimals'))}; fonte {codigo_inline(fonte.get('source_url'))} em {fonte.get('observed_at') or 'sem dado'}"
        )
    homonimos = identidade.get("homonimos") or []
    linhas.append("- Homônimos conhecidos: " + (codigo_inline(encurtar_hex64(comum.json_canonico(homonimos))[:300]) if homonimos else "nenhum registrado"))
    divergencias = identidade.get("divergencias") or []
    if divergencias:
        linhas.append("- Divergências: " + codigo_inline(encurtar_hex64(comum.json_canonico(divergencias))[:300]))
    linhas.append("")
    linhas += ["## Origem da ideia", ""] + linhas_citadas(dados.get("origem_ideia")) + [""]
    snapshot = dados.get("snapshot") or {}
    mercado = snapshot.get("mercado") or {}
    linhas += [f"## Snapshot ({snapshot.get('as_of')})", "", "| Campo | Valor | Fonte | Observado em |", "|---|---|---|---|"]
    for campo in CAMPOS_MERCADO + CAMPOS_MERCADO_EXTRAS:
        registro = mercado.get(campo)
        fonte = registro.get("source_url") if isinstance(registro, dict) else None
        instante = registro.get("observed_at") if isinstance(registro, dict) else None
        valor_campo = formatar_preco_usd(registro) if campo == "preco_usd" else formatar_registro(registro)
        linhas.append(f"| {campo} | {valor_campo} | {celula(rotulo_fonte(fonte))} | {celula(instante or 'sem dado')} |")
    preco_usd = mercado.get("preco_usd")
    cenarios_registro = dados.get("cenarios") if isinstance(dados.get("cenarios"), dict) else {}
    cenarios_dados = cenarios_registro.get("dados") if isinstance(cenarios_registro.get("dados"), dict) else {}
    cambio = cenarios_dados.get("cambio") if isinstance(cenarios_dados.get("cambio"), dict) else {}
    taxa_usd_brl = cambio.get("usd_brl")
    preco_usd_valor = comum.numero(preco_usd.get("valor")) if eh_valor_rastreavel(preco_usd) else None
    taxa_usd_brl_valor = comum.numero(taxa_usd_brl.get("valor")) if eh_valor_rastreavel(taxa_usd_brl) else None
    if preco_usd_valor is not None and taxa_usd_brl_valor is not None:
        preco_brl = preco_usd_valor * taxa_usd_brl_valor
        cambio_fonte = taxa_usd_brl.get("source_url") if isinstance(taxa_usd_brl, dict) else None
        cambio_observado = taxa_usd_brl.get("observed_at") if isinstance(taxa_usd_brl, dict) else None
        linhas.append(
            f"- Preço unitário convertido: R$ {preco_brl:.10g} por token (preço {formatar_preco_usd(preco_usd)} × câmbio USD/BRL {taxa_usd_brl_valor:,.4f}; câmbio efetivo de {cambio.get('data_efetiva') or 'sem dado'}, observado em {cambio_observado or 'sem dado'} via {codigo_inline(rotulo_fonte(cambio_fonte))})"
        )
    else:
        linhas.append("- Preço unitário em BRL: sem dado (preço USD ou câmbio USD/BRL indisponível)")
    par = snapshot.get("maior_par")
    if isinstance(par, dict):
        linhas.append("")
        linhas.append(
            f"- Maior par: {codigo_inline(encurtar_hex64(par['endereco_par']) if par.get('endereco_par') else None)} em {celula(par.get('dex_id') or 'sem dado')} ({celula(par.get('versao') or 'versão desconhecida')}), liquidez conservadora {formatar_registro(par.get('liquidez_conservadora_usd'))} USD"
        )
    linhas.append("")
    onde = dados.get("onde_negociavel")
    linhas += ["## Onde é negociável", ""]
    if isinstance(onde, dict) and not comum.eh_sem_dado(onde):
        brasileiras = onde.get("brasileira") or []
        estrangeiras = onde.get("estrangeira") or []
        linhas.append("- Exchange brasileira: " + (", ".join(codigo_inline(item) for item in brasileiras) if brasileiras else "nenhuma"))
        linhas.append("- Exchange estrangeira: " + (", ".join(codigo_inline(item) for item in estrangeiras) if estrangeiras else "nenhuma"))
        linhas.append(f"- Só DEX: {'sim' if onde.get('so_dex') else 'não'}")
    else:
        linhas.append(f"- {formatar_registro(onde)}")
    linhas.append("")
    mecanismo = dados.get("mecanismo_valor")
    linhas += ["## Mecanismo de captura de valor", ""]
    if isinstance(mecanismo, dict) and mecanismo.get("texto"):
        linhas.append(f"{mecanismo.get('texto')} (evidência {mecanismo.get('evidence_id') or 'nenhuma'})")
    else:
        linhas.append("sem dado")
    linhas.append("")
    linhas += secao_gate(dados)
    contratese = dados.get("contratese")
    linhas += [f"## Contratese (gravada em {dados.get('contratese_em') or 'sem dado'})", ""]
    if isinstance(contratese, dict):
        for objecao in contratese.get("objecoes") or []:
            linhas.append(f"- {celula(objecao.get('texto'))} (evidência {objecao.get('evidence_id')})")
        linhas.append(f"- Modelo da contratese: {codigo_inline(contratese.get('modelo'))}")
    else:
        linhas.append("Ainda não escrita (contestar.py preparar e contestar.py gravar).")
    linhas.append("")
    linhas += [f"## Tese (gravada em {dados.get('tese_em') or 'sem dado'})", ""]
    linhas.append(str(dados.get("tese")) if dados.get("tese") else "Sem tese escrita.")
    linhas.append("")
    linhas += ["## Catalisadores", ""]
    catalisadores = dados.get("catalisadores") or []
    for item in catalisadores:
        linhas.append(f"- {item.get('data')}: {celula(item.get('texto'))} (evidência {item.get('evidence_id')})")
    if not catalisadores:
        linhas.append("Nenhum registrado.")
    linhas.append("")
    linhas += secao_cenarios(dados)
    linhas += ["## Riscos", ""]
    riscos = dados.get("riscos") or []
    for item in riscos:
        linhas.append(f"- {celula(item.get('texto'))}" + (f" (evidência {item.get('evidence_id')})" if item.get("evidence_id") else ""))
    if not riscos:
        linhas.append("Nenhum registrado.")
    linhas.append("")
    linhas += ["## Lacunas", ""]
    for item in dados.get("lacunas") or []:
        linhas.append(f"- {celula(item.get('texto'))} ({item.get('origem')})")
    linhas.append("")
    linhas += ["## Condições de invalidação", ""]
    invalidacoes = dados.get("invalidacoes") or []
    if invalidacoes:
        linhas += ["| Métrica | Operador | Limiar | Prazo |", "|---|---|---|---|"]
        for item in invalidacoes:
            linhas.append(f"| {item.get('metrica')} | {codigo_inline(item.get('operador'))} | {formatar_numero(item.get('limiar'))} | {item.get('prazo')} |")
    else:
        linhas.append("Nenhuma registrada.")
    linhas.append("")
    linhas += ["## Regra de realização", "", celula(dados.get("regra_realizacao") or "sem dado"), ""]
    linhas += ["## Rubrica (ordinal, sem pesos)", "", "| Dimensão | Nível | Motivo | Evidência |", "|---|---|---|---|"]
    rubrica = dados.get("rubrica") or {}
    for dimensao in DIMENSOES_RUBRICA:
        item = rubrica.get(dimensao) if isinstance(rubrica.get(dimensao), dict) else {}
        linhas.append(
            f"| {NOMES_DIMENSOES[dimensao]} | {celula(item.get('nivel') or 'sem dado')} | {celula(item.get('motivo') or '')} | {celula(item.get('evidence_id') or 'nenhuma')} |"
        )
    linhas.append("")
    linhas.append(f"Cobertura: {cobertura.get('texto', 'sem dado')}. Campos sem dado contam no total e nunca viram zero.")
    linhas.append("")
    linhas += ["## Evento-alvo e horizonte", ""]
    linhas.append(f"- Evento-alvo: {dados.get('evento_alvo')}")
    linhas.append(f"- Moeda de referência: {dados.get('moeda_referencia')}")
    linhas.append(f"- Horizonte: {dados.get('horizonte_meses')} meses")
    linhas.append(f"- Data de revisão: {dados.get('data_revisao')}")
    linhas.append(f"- impacto fiscal: {dados.get('impacto_fiscal')}")
    linhas.append("")
    d5 = dados.get("d5") or {}
    custos = d5.get("custos") or {}
    linhas += ["## Parâmetros do investidor (D5)", ""]
    linhas.append(f"- Ordem de referência (USD): {formatar_registro(d5.get('ordem_referencia_usd'))}")
    linhas.append(f"- Limite de perda por posição (%): {formatar_registro(d5.get('limite_perda_pct'))}")
    linhas.append(f"- Período de espera (horas): {formatar_registro(d5.get('periodo_espera_horas'))}")
    linhas.append(f"- Custos (%): taxa {formatar_registro(custos.get('taxa_negociacao_pct'))}, spread {formatar_registro(custos.get('spread_pct'))}")
    linhas.append("")
    linhas += ["## Decisão do investidor", ""]
    decisao = dados.get("decisao_investidor")
    if isinstance(decisao, dict):
        linhas.append(f"Registrada em {decisao.get('data')} pelo investidor, com as palavras dele:")
        linhas.append("")
        linhas += linhas_citadas(f"Decisão: {decisao.get('decisao')}")
        linhas.append(">")
        linhas += linhas_citadas(f"Motivo: {decisao.get('motivo')}")
        linhas.append("")
        linhas.append(f"- Confiança declarada: {decisao.get('confianca')}")
    else:
        linhas.append("Ainda não registrada. Só o investidor preenche este bloco (ficha.py decisao).")
    linhas.append(f"- p (probabilidade subjetiva do investidor para o evento-alvo): {formatar_registro(dados.get('p')) if dados.get('p') else 'não registrada'}")
    linhas.append("")
    linhas += ["## Evidências", ""]
    for item in dados.get("evidencias") or []:
        linhas.append(
            f"- {item.get('id')} ({item.get('tipo')}): {celula(item.get('resumo'))} — {codigo_inline(item.get('source_url'))} em {item.get('observed_at')}"
            + detalhe_auditoria(item)
        )
    linhas.append("")
    linhas += ["## Metodologia", ""]
    linhas.append(f"- Versão da metodologia: {dados.get('versao_metodologia')}")
    linhas.append(f"- Modelo usado: {codigo_inline(dados.get('modelo')) if dados.get('modelo') else 'não informado'}")
    linhas.append(f"- Criada em: {dados.get('criada_em')}; atualizada em: {dados.get('atualizada_em')}")
    linhas.append("")
    provedores = provedores_usados(dados)
    linhas += ["## Atribuição de dados", ""]
    linhas.append("- Dados de: " + (", ".join(provedores) if provedores else "nenhum provedor externo registrado") + ".")
    linhas.append("- Valores consultados nas datas indicadas; as fontes não asseguram exatidão. Respostas brutas ficam em data/raw, não neste arquivo.")
    linhas.append(f"- {ROTULO_HASH_MARKDOWN}{hash_conteudo(dados)}")
    linhas.append("")
    return "\n".join(linhas)


def evidencia_existente(dados: dict, evidence_id: Any, campo: str, obrigatoria: bool) -> Optional[str]:
    if evidence_id in (None, ""):
        if obrigatoria:
            raise ErroFicha(CODIGO_VALIDACAO, f"{campo}: evidence_id obrigatório")
        return None
    if not isinstance(evidence_id, str) or evidencia(dados, evidence_id) is None:
        raise ErroFicha(CODIGO_VALIDACAO, f"{campo}: evidence_id {quarentena.texto_tipado(str(evidence_id))} não existe na ficha")
    return evidence_id


def exigir_lista(conteudo: Any, campo: str, minimo: int = 0, maximo: int = LIMITE_ITENS) -> list:
    if not isinstance(conteudo, list):
        raise ErroFicha(CODIGO_ENTRADA, f"{campo}: lista JSON esperada")
    if len(conteudo) < minimo or len(conteudo) > maximo:
        raise ErroFicha(CODIGO_ENTRADA, f"{campo}: entre {minimo} e {maximo} itens")
    return conteudo


def normalizar_mecanismo(dados: dict, conteudo: Any, segredos: List[str]) -> dict:
    if isinstance(conteudo, str):
        conteudo = {"texto": conteudo, "evidence_id": None}
    if not isinstance(conteudo, dict):
        raise ErroFicha(CODIGO_ENTRADA, "mecanismo_valor: use {\"texto\", \"evidence_id\"}")
    texto, tipos = preparar_texto(conteudo.get("texto"), "mecanismo_valor.texto")
    segredos += tipos
    if not texto:
        raise ErroFicha(CODIGO_ENTRADA, "mecanismo_valor.texto vazio")
    return {"texto": texto, "evidence_id": evidencia_existente(dados, conteudo.get("evidence_id"), "mecanismo_valor", False)}


def normalizar_catalisadores(dados: dict, conteudo: Any, segredos: List[str]) -> list:
    saida = []
    for indice, item in enumerate(exigir_lista(conteudo, "catalisadores")):
        campo = f"catalisadores[{indice}]"
        if not isinstance(item, dict):
            raise ErroFicha(CODIGO_ENTRADA, f"{campo}: use {{\"texto\", \"data\", \"evidence_id\"}}")
        texto, tipos = preparar_texto(item.get("texto"), f"{campo}.texto")
        segredos += tipos
        if not texto:
            raise ErroFicha(CODIGO_ENTRADA, f"{campo}.texto vazio")
        if not data_valida(item.get("data")):
            raise ErroFicha(CODIGO_ENTRADA, f"{campo}.data: use AAAA-MM-DD")
        saida.append({"texto": texto, "data": item["data"], "evidence_id": evidencia_existente(dados, item.get("evidence_id"), campo, True)})
    return saida


def normalizar_riscos(dados: dict, conteudo: Any, segredos: List[str]) -> list:
    saida = []
    for indice, item in enumerate(exigir_lista(conteudo, "riscos")):
        campo = f"riscos[{indice}]"
        if isinstance(item, str):
            item = {"texto": item}
        if not isinstance(item, dict):
            raise ErroFicha(CODIGO_ENTRADA, f"{campo}: texto ou {{\"texto\", \"evidence_id\"}}")
        texto, tipos = preparar_texto(item.get("texto"), f"{campo}.texto")
        segredos += tipos
        if not texto:
            raise ErroFicha(CODIGO_ENTRADA, f"{campo}.texto vazio")
        saida.append({"texto": texto, "evidence_id": evidencia_existente(dados, item.get("evidence_id"), campo, False)})
    return saida


def normalizar_lacunas(dados: dict, conteudo: Any, segredos: List[str]) -> list:
    saida = []
    for indice, item in enumerate(exigir_lista(conteudo, "lacunas")):
        bruto = item.get("texto") if isinstance(item, dict) else item
        texto, tipos = preparar_texto(bruto, f"lacunas[{indice}]")
        segredos += tipos
        if not texto:
            raise ErroFicha(CODIGO_ENTRADA, f"lacunas[{indice}] vazia")
        saida.append({"texto": texto, "origem": "investigacao"})
    return saida


def validar_invalidacoes(conteudo: Any, hoje: Optional[str] = None) -> list:
    limite_inferior = hoje or comum.hoje_utc()
    saida = []
    for indice, item in enumerate(exigir_lista(conteudo, "invalidacoes", 1, 20)):
        campo = f"invalidacoes[{indice}]"
        if not isinstance(item, dict):
            raise ErroFicha(CODIGO_ENTRADA, f"{campo}: use {{\"metrica\", \"operador\", \"limiar\", \"prazo\"}}")
        metrica = item.get("metrica")
        if metrica not in METRICAS_INVALIDACAO:
            raise ErroFicha(CODIGO_ENTRADA, f"{campo}.metrica fora da lista: " + ", ".join(METRICAS_INVALIDACAO))
        operador = item.get("operador")
        if operador not in OPERADORES:
            raise ErroFicha(CODIGO_ENTRADA, f"{campo}.operador fora da lista: " + " ".join(OPERADORES))
        bruto = item.get("limiar")
        limiar = comum.numero(bruto) if isinstance(bruto, (int, float)) and not isinstance(bruto, bool) else None
        if limiar is None:
            raise ErroFicha(CODIGO_ENTRADA, f"{campo}.limiar deve ser número")
        prazo = item.get("prazo")
        if not data_valida(prazo):
            raise ErroFicha(CODIGO_ENTRADA, f"{campo}.prazo: use AAAA-MM-DD")
        if prazo < limite_inferior:
            raise ErroFicha(CODIGO_ENTRADA, f"{campo}.prazo já passou")
        saida.append({"metrica": metrica, "operador": operador, "limiar": limiar, "prazo": prazo})
    return saida


def normalizar_invalidacoes(dados: dict, conteudo: Any, segredos: List[str]) -> list:
    return validar_invalidacoes(conteudo)


def normalizar_regra(dados: dict, conteudo: Any, segredos: List[str]) -> str:
    texto, tipos = preparar_texto(conteudo, "regra_realizacao")
    segredos += tipos
    if not texto:
        raise ErroFicha(CODIGO_ENTRADA, "regra_realizacao vazia")
    return texto


def normalizar_rubrica(dados: dict, conteudo: Any, segredos: List[str]) -> dict:
    if not isinstance(conteudo, dict) or not conteudo:
        raise ErroFicha(CODIGO_ENTRADA, "rubrica: objeto {dimensão: {nivel, motivo, evidence_id}} esperado")
    atual = dict(dados.get("rubrica") or rubrica_inicial())
    for dimensao, item in conteudo.items():
        if dimensao not in DIMENSOES_RUBRICA:
            raise ErroFicha(CODIGO_ENTRADA, "rubrica: dimensão fora da lista: " + ", ".join(DIMENSOES_RUBRICA))
        if not isinstance(item, dict):
            raise ErroFicha(CODIGO_ENTRADA, f"rubrica.{dimensao}: use {{\"nivel\", \"motivo\", \"evidence_id\"}}")
        nivel = item.get("nivel")
        if nivel not in NIVEIS_RUBRICA:
            raise ErroFicha(CODIGO_ENTRADA, f"rubrica.{dimensao}.nivel: forte, neutro, fraco ou sem dado")
        motivo, tipos = preparar_texto(item.get("motivo"), f"rubrica.{dimensao}.motivo", 300)
        segredos += tipos
        if not motivo:
            raise ErroFicha(CODIGO_ENTRADA, f"rubrica.{dimensao}.motivo vazio")
        obrigatoria = nivel != "sem dado"
        atual[dimensao] = {"nivel": nivel, "motivo": motivo, "evidence_id": evidencia_existente(dados, item.get("evidence_id"), f"rubrica.{dimensao}", obrigatoria)}
    return atual


def normalizar_data_revisao(dados: dict, conteudo: Any, segredos: List[str]) -> str:
    if not data_valida(conteudo):
        raise ErroFicha(CODIGO_ENTRADA, "data_revisao: use uma string AAAA-MM-DD")
    if conteudo < comum.hoje_utc():
        raise ErroFicha(CODIGO_ENTRADA, "data_revisao já passou")
    return conteudo


def normalizar_explicacoes(dados: dict, conteudo: Any, segredos: List[str]) -> dict:
    if not isinstance(conteudo, dict) or not conteudo:
        raise ErroFicha(CODIGO_ENTRADA, "explicacoes_gate: objeto {codigo: texto} esperado")
    gate = dados.get("gate") or {}
    conhecidos = {variante for codigo in codigos_do_gate(gate, ("vetos", "requer_explicacao", "nao_verificado", "rotulos")) for variante in variantes_do_codigo(codigo)}
    atual = dict(dados.get("explicacoes_gate") or {})
    for codigo, bruto in conteudo.items():
        codigo_exibido = texto_curto_tipado(str(codigo), "explicacoes_gate (código)")
        if codigo not in conhecidos:
            raise ErroFicha(CODIGO_VALIDACAO, f"explicacoes_gate: código {codigo_exibido} não aparece no gate desta ficha")
        campo = f"explicacoes_gate.{codigo}"
        if isinstance(bruto, dict):
            texto_bruto, evidence_id = bruto.get("texto"), bruto.get("evidence_id")
        else:
            texto_bruto, evidence_id = bruto, None
        texto, tipos = preparar_texto(texto_bruto, campo, 500)
        segredos += tipos
        if not texto:
            raise ErroFicha(CODIGO_ENTRADA, f"{campo} vazia")
        if exige_fonte_primaria(codigo):
            citada = evidencia_existente(dados, evidence_id, campo, False)
            if citada is None or not cita_fonte_primaria(dados, {"evidence_id": citada}):
                raise ErroFicha(CODIGO_VALIDACAO, f"{campo}: {DICA_NV_SOURCIFY}; nada foi gravado")
            atual[codigo] = {"texto": texto, "evidence_id": citada}
        elif evidence_id not in (None, ""):
            atual[codigo] = {"texto": texto, "evidence_id": evidencia_existente(dados, evidence_id, campo, True)}
        else:
            atual[codigo] = texto
    return atual


def normalizar_origem(dados: dict, conteudo: Any, segredos: List[str]) -> str:
    if not isinstance(conteudo, str):
        raise ErroFicha(CODIGO_ENTRADA, "origem_ideia: texto esperado")
    limpo = texto_curto_emissor(conteudo, "origem_ideia")
    if not limpo:
        raise ErroFicha(CODIGO_ENTRADA, "origem_ideia vazia")
    return limpo


def normalizar_modelo(dados: dict, conteudo: Any, segredos: List[str]) -> str:
    texto = texto_curto_tipado(conteudo, "modelo")
    if not texto:
        raise ErroFicha(CODIGO_ENTRADA, "modelo: texto esperado")
    return texto


NORMALIZADORES = {
    "mecanismo_valor": normalizar_mecanismo,
    "catalisadores": normalizar_catalisadores,
    "riscos": normalizar_riscos,
    "lacunas": normalizar_lacunas,
    "invalidacoes": normalizar_invalidacoes,
    "regra_realizacao": normalizar_regra,
    "rubrica": normalizar_rubrica,
    "data_revisao": normalizar_data_revisao,
    "explicacoes_gate": normalizar_explicacoes,
    "origem_ideia": normalizar_origem,
    "modelo": normalizar_modelo,
}


def invalidacoes_ja_verdadeiras(dados: dict) -> List[str]:
    mercado = (dados.get("snapshot") or {}).get("mercado") or {}
    verdadeiras = []
    for item in dados.get("invalidacoes") or []:
        registro = mercado.get(item.get("metrica"))
        atual = comum.numero(registro.get("valor")) if eh_valor_rastreavel(registro) else None
        if atual is None:
            continue
        if comparar(atual, item.get("operador"), item.get("limiar")):
            verdadeiras.append(f"{item.get('metrica')} {item.get('operador')} {formatar_numero(item.get('limiar'))}")
    return verdadeiras


def comparar(atual: float, operador: Any, limiar: Any) -> bool:
    referencia = comum.numero(limiar)
    if referencia is None:
        return False
    if operador == "<":
        return atual < referencia
    if operador == "<=":
        return atual <= referencia
    if operador == ">":
        return atual > referencia
    if operador == ">=":
        return atual >= referencia
    return False


def proximo_id_evidencia(dados: dict) -> str:
    maior = 0
    for item in dados.get("evidencias") or []:
        identificador = str(item.get("id") or "")
        if identificador.startswith("E") and identificador[1:].isdigit():
            maior = max(maior, int(identificador[1:]))
    return f"E{maior + 1}"


def ler_arquivo_json(caminho: str) -> Any:
    try:
        return comum.ler_json(Path(caminho).expanduser())
    except (OSError, ValueError):
        raise ErroFicha(CODIGO_ENTRADA, "arquivo JSON ausente ou inválido")


def data_revisao_efetiva(ficha_id: str, dados: dict) -> Any:
    if not esta_congelada(ficha_id):
        return dados.get("data_revisao")
    import ledger

    try:
        efetivos = ledger.estado_efetivo(ledger.registros())
    except ledger.ErroFicha:
        return "sem dado (livro ilegível; rode ledger.py verify)"
    estado = efetivos.get(ficha_id)
    if estado is None:
        return "sem dado (ficha sem entrada no livro; rode ledger.py verify)"
    return estado["entrada"].get("data_revisao")


def proximo_passo(dados: dict, ficha_id: str) -> str:
    import validar_ficha

    status = dados.get("status")
    if esta_congelada(ficha_id):
        return (
            f"ficha registrada no livro, revisão em {data_revisao_efetiva(ficha_id, dados)}: revisar.py pendentes "
            f"(ou ledger.py list-due) mostra quando vence; campo corrigível só muda por ledger.py corrigir {ficha_id}"
        )
    if validar_ficha.falhas_que_barram_pelo_gate(ficha_id, dados):
        return validar_ficha.orientacao_da_ficha_barrada(dados)
    if status == STATUS_RASCUNHO and (dados.get("gate") or {}).get("veredito") == "VETO":
        return f"gate com VETO: a ficha só fecha como \"não investigável\" (ficha.py status {ficha_id} \"não investigável\")"
    if status == STATUS_RASCUNHO and dados.get("contratese") is None:
        return f"contestar.py preparar {ficha_id}; depois contestar.py gravar {ficha_id} <resposta.json>"
    if status == STATUS_RASCUNHO and not dados.get("tese"):
        return f"ficha.py tese {ficha_id} <tese.md>, ou ficha.py status {ficha_id} \"sem tese\""
    if status == STATUS_RASCUNHO:
        return f"ficha.py status {ficha_id} tese | \"sem tese\" | \"não investigável\""
    if status == STATUS_TESE and not dados.get("decisao_investidor"):
        return "aguardar o período de espera e registrar só o que o investidor disser (ficha.py decisao)"
    return f"validar_ficha.py {ficha_id}; depois ledger.py registrar {ficha_id}"


def comando_config(args: argparse.Namespace) -> int:
    investidor = {
        "ordem_referencia_usd": args.ordem_usd,
        "limite_perda_pct": args.limite_perda_pct,
        "periodo_espera_horas": args.espera_horas,
        "custos": {"taxa_negociacao_pct": args.taxa_pct, "spread_pct": args.spread_pct},
        "registrado_em": comum.agora_utc(),
    }
    erros = validar_investidor(investidor)
    if erros:
        raise ErroFicha(CODIGO_ENTRADA, "D5 inválido: " + "; ".join(erros))
    comum.gravar_json(comum.caminho_dados("config", "investidor.json"), investidor)
    print(
        f"D5 registrado: ordem de referência US$ {formatar_numero(float(args.ordem_usd))}, limite de perda {formatar_numero(float(args.limite_perda_pct))}%, "
        f"espera de {args.espera_horas} h, custos {formatar_numero(float(args.taxa_pct))}% + spread {formatar_numero(float(args.spread_pct))}%."
    )
    print("Fichas já criadas mantêm a cópia de D5 do momento em que foram iniciadas.")
    return CODIGO_OK


def comando_iniciar(args: argparse.Namespace) -> int:
    ficha_id = validar_ficha_id(args.ficha_id)
    investidor, erros = ler_investidor()
    if investidor is None:
        raise ErroFicha(CODIGO_DECISAO, MENSAGEM_D5_AUSENTE + (" (" + "; ".join(erros) + ")" if erros else ""))
    caminho_snapshot = arquivo_da_ficha(ficha_id, "snapshot.json")
    if not caminho_snapshot.exists():
        raise ErroFicha(CODIGO_ENTRADA, f"snapshot.json ausente: rode snapshot.py coletar <asset_key> --ficha-id {ficha_id}")
    if arquivo_da_ficha(ficha_id, "ficha.json").exists():
        raise ErroFicha(CODIGO_ENTRADA, f"ficha {ficha_id} já existe; use ficha.py ver {ficha_id}")
    try:
        snapshot = comum.ler_json(caminho_snapshot)
    except (OSError, ValueError):
        raise ErroFicha(CODIGO_VALIDACAO, "snapshot.json ilegível")
    if not isinstance(snapshot, dict):
        raise ErroFicha(CODIGO_VALIDACAO, "snapshot.json ilegível")
    if snapshot.get("ficha_id") not in (None, ficha_id):
        raise ErroFicha(CODIGO_ENTRADA, "snapshot.json pertence a outra ficha")
    try:
        comum.separar_asset_key(snapshot.get("asset_key"))
    except ValueError:
        raise ErroFicha(CODIGO_ENTRADA, "snapshot.json sem asset_key válido")
    dados = montar_ficha(ficha_id, snapshot, comum.sha256_arquivo(caminho_snapshot), investidor, args.modelo, args.origem)
    dados = salvar_ficha(ficha_id, dados)
    identidade = dados["identidade"]
    print(f"Ficha {ficha_id} criada (rascunho) para {dados['asset_key']}.")
    print(f"Nome e símbolo ({quarentena.ROTULO_EMISSOR}): {codigo_inline(identidade.get('nome'))} / {codigo_inline(identidade.get('simbolo'))}")
    print(f"Gate: {dados['gate'].get('veredito')} ({ROTULO_GATE}). Cobertura: {dados['cobertura']['texto']}.")
    if not identidade.get("confirmada"):
        print("Identidade não confirmada: a ficha não pode chegar a status tese.")
    print("Próximo passo: " + proximo_passo(dados, ficha_id))
    return CODIGO_OK


def dados_da_auditoria(endereco: str, contrato_bruto: Any, dados: dict) -> dict:
    if contrato_bruto is None:
        raise ErroFicha(CODIGO_ENTRADA, "--tipo auditoria exige --contrato (endereço 0x com 40 hex ou hash de commit com 7 a 40 hex)")
    contrato, contrato_tipo = contrato_do_investidor(contrato_bruto)
    partes = urlparse(endereco)
    if "@" in partes.netloc:
        raise ErroFicha(CODIGO_ENTRADA, "--url: URL com userinfo (@ antes do host) não vale como auditoria")
    dominios, ultimo = lista_auditores_atual()
    if not dominios or ultimo is None:
        raise ErroFicha(CODIGO_DECISAO, f"lista de auditores vazia: nenhuma auditoria vale como fonte até o investidor escolher os domínios. Para acrescentar: {COMO_ADICIONAR_AUDITOR}")
    dominio = dominio_coberto(host_da_url(endereco), dominios)
    if dominio is None:
        raise ErroFicha(CODIGO_VALIDACAO, "--url: o host não é um domínio da lista de auditores (nem subdomínio dele); nada foi gravado. Veja ficha.py auditores listar")
    if contrato_fora_do_ativo(dados, contrato, contrato_tipo):
        raise ErroFicha(
            CODIGO_VALIDACAO,
            "--contrato: o endereço não é o do ativo da ficha nem uma implementação registrada no gate; a auditoria tem de ser do contrato implantado. Nada foi gravado",
        )
    return {
        "categoria": CATEGORIA_AUDITORIA,
        "contrato": contrato,
        "contrato_tipo": contrato_tipo,
        "dominio_auditor": dominio,
        "lista_auditores_seq": ultimo.get("seq"),
        "lista_auditores_hash": ultimo.get("hash"),
    }


def comando_fonte(args: argparse.Namespace) -> int:
    ficha_id = validar_ficha_id(args.ficha_id)
    exigir_editavel(ficha_id)
    dados = carregar_ficha(ficha_id)
    endereco = validar_url(args.url)
    tipo = TIPOS_PEDIDOS_FONTE[args.tipo]
    if args.tipo == CATEGORIA_AUDITORIA:
        recusar_instrucao(endereco, "--url")
        auditoria = dados_da_auditoria(endereco, args.contrato, dados)
    elif args.contrato is not None:
        raise ErroFicha(CODIGO_ENTRADA, "--contrato só vale com --tipo auditoria")
    else:
        auditoria = {}
    observado = normalizar_instante(args.observed_at, "--observed-at")
    if comum.para_datetime(observado) > comum.para_datetime(comum.agora_utc()):
        raise ErroFicha(CODIGO_ENTRADA, "--observed-at no futuro")
    externas = [item for item in dados.get("evidencias") or [] if item.get("tipo") in TIPOS_FONTE_EXTERNA]
    if len(externas) >= LIMITE_FONTES:
        raise ErroFicha(CODIGO_ENTRADA, f"limite de {LIMITE_FONTES} fontes por investigação atingido")
    resumo, segredos = preparar_texto(args.resumo, "--resumo", LIMITE_RESUMO)
    if not resumo:
        raise ErroFicha(CODIGO_ENTRADA, "--resumo vazio")
    if auditoria:
        recusar_instrucao(resumo, "--resumo")
    identificador = proximo_id_evidencia(dados)
    registro = {"id": identificador, "tipo": tipo, "source_url": endereco, "observed_at": observado, "resumo": resumo, "registrada_em": comum.agora_utc()}
    registro.update(auditoria)
    dados.setdefault("evidencias", []).append(registro)
    salvar_ficha(ficha_id, dados)
    if auditoria:
        print(
            f"Evidência {identificador} ({tipo}, auditoria) registrada na ficha {ficha_id}: domínio {codigo_inline(auditoria['dominio_auditor'])}, "
            f"lista de auditores no registro {auditoria['lista_auditores_seq']} (versão {str(auditoria['lista_auditores_hash'])[:16]})."
        )
    else:
        print(f"Evidência {identificador} ({tipo}) registrada na ficha {ficha_id}.")
    return CODIGO_OK


def comando_auditores(args: argparse.Namespace) -> int:
    if args.acao == "listar":
        if args.dominio is not None:
            raise ErroFicha(CODIGO_ENTRADA, "auditores listar não recebe domínio")
        dominios, ultimo = lista_auditores_atual()
        if not dominios:
            print(f"Lista de auditores vazia: nenhuma auditoria vale como fonte. Para acrescentar: {COMO_ADICIONAR_AUDITOR}")
        else:
            print(f"Lista de auditores ({len(dominios)} domínio(s)), registro {ultimo.get('seq')} (versão {str(ultimo.get('hash'))[:16]}):")
            for dominio in dominios:
                print(f"- {codigo_inline(dominio)}")
        return CODIGO_OK
    if args.dominio is None:
        raise ErroFicha(CODIGO_ENTRADA, f"auditores {args.acao} exige o domínio")
    dominio = dominio_do_investidor(args.dominio)
    dominios, _ultimo = lista_auditores_atual()
    if args.acao == ACAO_ADICIONAR and dominio in dominios:
        raise ErroFicha(CODIGO_ENTRADA, f"{codigo_inline(dominio)} já está na lista de auditores; nada foi gravado")
    if args.acao == ACAO_REMOVER and dominio not in dominios:
        raise ErroFicha(CODIGO_ENTRADA, f"{codigo_inline(dominio)} não está na lista de auditores; nada foi gravado")
    registro = {
        "tipo": TIPO_REGISTRO_AUDITOR,
        "acao": args.acao,
        "dominio": dominio,
        "registrado_por": "investidor",
        "created_at_utc": comum.agora_utc(),
    }
    try:
        completo = cadeia.acrescentar(comum.caminho_dados("config", NOME_LISTA_AUDITORES), registro)
    except ValueError as erro:
        raise ErroFicha(CODIGO_VALIDACAO, f"nada foi gravado: {erro}")
    verbo = "acrescentado à" if args.acao == ACAO_ADICIONAR else "removido da"
    print(f"Domínio {codigo_inline(dominio)} {verbo} lista de auditores (registro {completo['seq']}, versão {completo['hash'][:16]}).")
    print("Evidências já registradas guardam a versão da lista do momento em que entraram.")
    return CODIGO_OK


def comando_definir(args: argparse.Namespace) -> int:
    ficha_id = validar_ficha_id(args.ficha_id)
    campo = str(args.campo or "").strip()
    if campo in CAMPOS_RESERVADOS:
        raise ErroFicha(CODIGO_ENTRADA, f"campo {campo} não pode ser definido aqui: {CAMPOS_RESERVADOS[campo]}")
    if campo not in NORMALIZADORES:
        raise ErroFicha(CODIGO_ENTRADA, "campo fora da lista; permitidos: " + ", ".join(CAMPOS_DEFINIVEIS))
    exigir_editavel(ficha_id)
    if campo == "explicacoes_gate":
        exigir_protocolo_da_ficha()
    dados = carregar_ficha(ficha_id)
    conteudo = ler_arquivo_json(args.arquivo)
    segredos: List[str] = []
    novo = NORMALIZADORES[campo](dados, conteudo, segredos)
    dados[campo] = novo
    dados = salvar_ficha(ficha_id, dados)
    print(f"Campo {campo} definido na ficha {ficha_id}. Cobertura: {dados['cobertura']['texto']}.")
    if campo == "invalidacoes":
        verdadeiras = invalidacoes_ja_verdadeiras(dados)
        if verdadeiras:
            print("Aviso: estas condições já são verdadeiras no snapshot atual: " + "; ".join(verdadeiras))
    return CODIGO_OK


def comando_tese(args: argparse.Namespace) -> int:
    ficha_id = validar_ficha_id(args.ficha_id)
    exigir_editavel(ficha_id)
    dados = carregar_ficha(ficha_id)
    if dados.get("status") != STATUS_RASCUNHO:
        raise ErroFicha(CODIGO_ORDEM, "status final já definido; a tese não muda depois do status")
    if not dados.get("contratese") or not dados.get("contratese_em"):
        raise ErroFicha(CODIGO_ORDEM, f"contratese ausente: rode contestar.py preparar {ficha_id} e contestar.py gravar antes da tese")
    agora = comum.agora_utc()
    if not anterior(dados.get("contratese_em"), agora):
        raise ErroFicha(CODIGO_ORDEM, "o relógio não avançou desde a contratese; a tese precisa de horário posterior")
    try:
        bruto = Path(args.arquivo).expanduser().read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise ErroFicha(CODIGO_ENTRADA, "arquivo da tese ausente ou ilegível")
    texto, segredos = preparar_texto(bruto, "tese", LIMITE_TESE)
    if not texto:
        raise ErroFicha(CODIGO_ENTRADA, "tese vazia")
    dados["tese"] = texto
    dados["tese_em"] = agora
    salvar_ficha(ficha_id, dados)
    print(f"Tese gravada na ficha {ficha_id} em {agora} (contratese em {dados.get('contratese_em')}).")
    print("Próximo passo: " + proximo_passo(dados, ficha_id))
    return CODIGO_OK


def comando_status(args: argparse.Namespace) -> int:
    ficha_id = validar_ficha_id(args.ficha_id)
    pedido = normalizar_status(args.status)
    exigir_editavel(ficha_id)
    exigir_protocolo_da_ficha()
    dados = carregar_ficha(ficha_id)
    if dados.get("decisao_investidor"):
        raise ErroFicha(CODIGO_ORDEM, "decisão do investidor já registrada; o status não muda depois dela")
    final, motivos = avaliar_status(dados, pedido)
    if final is None:
        print(f"Status \"{pedido}\" recusado para a ficha {ficha_id}:", file=sys.stderr)
        for motivo in motivos:
            print(f"- {motivo}", file=sys.stderr)
        return CODIGO_VALIDACAO
    dados["status"] = final
    dados["status_em"] = comum.agora_utc()
    dados["status_motivo"] = "; ".join(motivos) if motivos else None
    salvar_ficha(ficha_id, dados)
    if final != pedido:
        print(f"Status \"{pedido}\" não aplicado: a ficha {ficha_id} ficou \"{final}\".", file=sys.stderr)
        for motivo in motivos:
            print(f"- {motivo}", file=sys.stderr)
        if ORIENTACAO_NV_HOST_NAO_PERMITIDO not in motivos:
            print("Registre a explicação com ficha.py definir <id> explicacoes_gate arquivo.json e peça o status de novo.", file=sys.stderr)
        return CODIGO_VALIDACAO
    print(f"Status da ficha {ficha_id}: {final}.")
    print("Próximo passo: " + proximo_passo(dados, ficha_id))
    return CODIGO_OK


def comando_decisao(args: argparse.Namespace) -> int:
    ficha_id = validar_ficha_id(args.ficha_id)
    exigir_editavel(ficha_id)
    dados = carregar_ficha(ficha_id)
    if dados.get("status") not in STATUS_FINAIS:
        raise ErroFicha(CODIGO_ORDEM, "defina o status final antes da decisão (ficha.py status)")
    espera_registro = (dados.get("d5") or {}).get("periodo_espera_horas")
    espera = comum.numero(espera_registro.get("valor")) if isinstance(espera_registro, dict) else None
    if espera is None:
        raise ErroFicha(CODIGO_DECISAO, MENSAGEM_D5_AUSENTE)
    referencia = dados.get("status_em") or dados.get("criada_em")
    liberada_em = somar_horas(referencia, espera)
    agora = comum.agora_utc()
    if comum.para_datetime(agora) < comum.para_datetime(liberada_em):
        raise ErroFicha(CODIGO_ORDEM, f"período de espera de {formatar_numero(espera)} h: a decisão só pode ser registrada a partir de {liberada_em}")
    decisao, _segredos_decisao = preparar_texto(args.decisao, "--decisao", 500, checar_vocabulario=False)
    motivo, _segredos_motivo = preparar_texto(args.motivo, "--motivo", 1000, checar_vocabulario=False)
    if not decisao or not motivo:
        raise ErroFicha(CODIGO_ENTRADA, "--decisao e --motivo não podem ficar vazios")
    probabilidade = None
    if args.p is not None:
        probabilidade = comum.numero(args.p)
        if probabilidade is None or not (0.0 <= probabilidade <= 1.0):
            raise ErroFicha(CODIGO_ENTRADA, "--p deve estar entre 0 e 1")
    dados["decisao_investidor"] = {"decisao": decisao, "motivo": motivo, "confianca": args.confianca, "data": agora, "registrado_por": "investidor"}
    dados["p"] = comum.valor(probabilidade, FONTE_INVESTIDOR_DECISAO, agora) if probabilidade is not None else None
    salvar_ficha(ficha_id, dados)
    print(f"Decisão do investidor registrada na ficha {ficha_id} em {agora} (o texto não é repetido aqui).")
    print("p registrada." if probabilidade is not None else "p não informada.")
    print("Próximo passo: " + proximo_passo(dados, ficha_id))
    return CODIGO_OK


def comando_cenarios(args: argparse.Namespace) -> int:
    ficha_id = validar_ficha_id(args.ficha_id)
    exigir_editavel(ficha_id)
    dados = carregar_ficha(ficha_id)
    registro = registro_cenarios(ficha_id)
    if registro is None:
        raise ErroFicha(CODIGO_ENTRADA, f"cenarios.json ausente: rode cenarios.py calcular --ficha {ficha_id}")
    dados["cenarios"] = registro
    salvar_ficha(ficha_id, dados)
    conteudo = registro.get("dados") or {}
    print(f"Cenários carregados na ficha {ficha_id}: {len(conteudo.get('linhas') or [])} linhas, {len(conteudo.get('ocultos') or [])} múltiplos ocultos sem taxa-base.")
    return CODIGO_OK


def comando_render(args: argparse.Namespace) -> int:
    ficha_id = validar_ficha_id(args.ficha_id)
    dados, divergente = carregar_para_leitura(ficha_id)
    caminho = escrever_markdown(ficha_id, dados)
    print(f"ficha.md escrita em {caminho}" + (" a partir de congelada.json" if esta_congelada(ficha_id) else ""))
    if divergente:
        print(AVISO_FICHA_DIVERGENTE, file=sys.stderr)
        return CODIGO_VALIDACAO
    return CODIGO_OK


def comando_ver(args: argparse.Namespace) -> int:
    ficha_id = validar_ficha_id(args.ficha_id)
    dados, divergente = carregar_para_leitura(ficha_id)
    identidade = dados.get("identidade") or {}
    gate = dados.get("gate") or {}
    d5 = dados.get("d5") or {}
    print(f"Ficha {ficha_id} — {dados.get('asset_key')}")
    print(f"Nome e símbolo ({quarentena.ROTULO_EMISSOR}): {codigo_inline(identidade.get('nome'))} / {codigo_inline(identidade.get('simbolo'))}")
    print(f"Identidade confirmada: {'sim' if identidade.get('confirmada') else 'não'}")
    print(f"Status: {dados.get('status')}" + (" (registrada no livro)" if esta_congelada(ficha_id) else ""))
    pendentes = pendencias_gate(dados)
    print(f"Gate: {gate.get('veredito')} ({ROTULO_GATE}); pendências sem explicação: " + (", ".join(pendentes) if pendentes else "nenhuma"))
    print(f"Cobertura: {(dados.get('cobertura') or {}).get('texto')}")
    print(f"Contratese em: {dados.get('contratese_em') or 'ausente'}; tese em: {dados.get('tese_em') or 'ausente'}")
    print(f"D5: ordem {formatar_registro(d5.get('ordem_referencia_usd'))} USD, limite de perda {formatar_registro(d5.get('limite_perda_pct'))}%")
    print(f"Evidências: {len(dados.get('evidencias') or [])}; invalidações: {len(dados.get('invalidacoes') or [])}; revisão em {data_revisao_efetiva(ficha_id, dados)}")
    print(f"Decisão do investidor: {'registrada' if dados.get('decisao_investidor') else 'ausente'}")
    print(f"impacto fiscal: {dados.get('impacto_fiscal')}")
    print("Próximo passo: " + proximo_passo(dados, ficha_id))
    if divergente:
        print(AVISO_FICHA_DIVERGENTE, file=sys.stderr)
        return CODIGO_VALIDACAO
    return CODIGO_OK


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ficha.py",
        description="Ficha de investigação do cripton: D5, montagem a partir do snapshot, fontes (auditoria só no domínio de um auditor da lista do investidor), campos narrativos, tese, status, decisão do investidor e Markdown.",
    )
    sub = parser.add_subparsers(dest="comando", metavar="comando")
    sub.required = True
    config = sub.add_parser("config", help="registra D5: tamanho de ordem de referência, limite de perda e custos")
    config.add_argument("--ordem-usd", type=float, required=True, help="tamanho de ordem de referência em USD (> 0)")
    config.add_argument("--limite-perda-pct", type=float, required=True, help="limite de perda por posição em %% (0 < x <= 100)")
    config.add_argument("--espera-horas", type=int, default=24, help="período de espera entre ficha e decisão (padrão 24)")
    config.add_argument("--taxa-pct", type=float, default=0.3, help="taxa de negociação em %% (padrão 0.3)")
    config.add_argument("--spread-pct", type=float, default=0.2, help="spread em %% (padrão 0.2)")
    iniciar = sub.add_parser("iniciar", help="cria ficha.json a partir de snapshot.json (exige D5)")
    iniciar.add_argument("ficha_id")
    iniciar.add_argument("--modelo", help="modelo de linguagem usado na investigação")
    iniciar.add_argument("--origem", help="origem da ideia, se diferente da registrada no snapshot")
    fonte = sub.add_parser("fonte", help="acrescenta uma evidência (resumo truncado; segredo é recusado com código 1)")
    fonte.add_argument("ficha_id")
    fonte.add_argument("--url", required=True)
    fonte.add_argument("--tipo", required=True, choices=tuple(TIPOS_PEDIDOS_FONTE), help="auditoria vira fonte_primaria só se o host da URL estiver na lista de auditores")
    fonte.add_argument("--contrato", help="com --tipo auditoria: endereço 0x com 40 hex ou hash de commit com 7 a 40 hex")
    fonte.add_argument("--observed-at", required=True, help="AAAA-MM-DDTHH:MM:SSZ (UTC)")
    fonte.add_argument("--resumo", required=True)
    auditores = sub.add_parser("auditores", help="lista de domínios de auditores escolhida pelo investidor (só acréscimo, com cadeia de hash)")
    auditores.add_argument("acao", choices=ACOES_LISTA_AUDITORES + ("listar",))
    auditores.add_argument("dominio", nargs="?")
    definir = sub.add_parser("definir", help="define um campo narrativo de lista fechada a partir de um arquivo JSON")
    definir.add_argument("ficha_id")
    definir.add_argument("campo", help="um de: " + ", ".join(CAMPOS_DEFINIVEIS))
    definir.add_argument("arquivo")
    tese = sub.add_parser("tese", help="grava a tese (exige contratese gravada antes)")
    tese.add_argument("ficha_id")
    tese.add_argument("arquivo")
    decisao = sub.add_parser("decisao", help="registra a decisão do investidor, só com o que ele disse")
    decisao.add_argument("ficha_id")
    decisao.add_argument("--decisao", required=True)
    decisao.add_argument("--motivo", required=True)
    decisao.add_argument("--confianca", required=True, choices=("baixa", "media", "alta"))
    decisao.add_argument("--p", type=float, help="probabilidade subjetiva do investidor para o evento-alvo (0 a 1)")
    status = sub.add_parser("status", help="define o status final: tese, \"sem tese\" ou \"não investigável\"")
    status.add_argument("ficha_id")
    status.add_argument("status")
    cenarios = sub.add_parser("cenarios", help="carrega cenarios.json na ficha")
    cenarios.add_argument("ficha_id")
    render = sub.add_parser("render", help="escreve ficha.md")
    render.add_argument("ficha_id")
    ver = sub.add_parser("ver", help="resumo curto da ficha")
    ver.add_argument("ficha_id")
    return parser


COMANDOS = {
    "config": comando_config,
    "iniciar": comando_iniciar,
    "fonte": comando_fonte,
    "auditores": comando_auditores,
    "definir": comando_definir,
    "tese": comando_tese,
    "decisao": comando_decisao,
    "status": comando_status,
    "cenarios": comando_cenarios,
    "render": comando_render,
    "ver": comando_ver,
}


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = construir_parser().parse_args(argv)
    try:
        return COMANDOS[args.comando](args)
    except ErroFicha as erro:
        print(erro.mensagem, file=sys.stderr)
        return erro.codigo
    except comum.ErroIsolamento:
        print("gravação fora de data/ bloqueada", file=sys.stderr)
        return CODIGO_VALIDACAO


if __name__ == "__main__":
    raise SystemExit(main())
