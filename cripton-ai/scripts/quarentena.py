from __future__ import annotations

import hashlib
import ipaddress
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from comum import normalizar_endereco, numero

ROTULO_EMISSOR = "texto do emissor"
LIMITE_TEXTO_EMISSOR = 32
LIMITE_TEXTO_TIPADO = 64
LIMITE_CHECAGEM_DE_INSTRUCAO = 1000
OMITIDO_INSTRUCAO = "[omitido: parece instrução]"
HOST_INVALIDO = "host inválido"
LIMITE_HOST = 253

CAMPOS_PROIBIDOS = frozenset(
    {
        "description",
        "methodology",
        "methodologyURL",
        "hallmarks",
        "audit_links",
        "audit_note",
        "url",
        "twitter",
        "github",
        "referralUrl",
        "logo",
        "deadUrl",
        "warningBanners",
        "domain",
        "websites",
        "socials",
        "links",
        "header",
        "openGraph",
        "icon",
        "imageUrl",
        "image",
        "agent_help",
        "source",
    }
)

_URL = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
_DOMINIO = re.compile(
    r"(?i)\b[\w-]+(?:\.[\w-]+)*\.(?:com|io|xyz|org|net|finance|app|fi|gg|ai|co|me|link|site|top|vip|pro|exchange|money|cash|fun|lol|sh|to)\b\S*"
)
_DOMINIO_QUALQUER_TLD = re.compile(r"\b[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}\b\S*")
_ARROBA = re.compile(r"@\w+")
PONTOS_DE_ROTULO = str.maketrans({"\u3002": ".", "\uff0e": ".", "\uff61": ".", "\ufe52": "."})
_CARACTERES_REMOVIDOS = re.compile(r"[<>`\[\]{}|\\$]")
_INVISIVEIS_FORA_DA_CATEGORIA_C = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\U000e0100-\U000e01ef]"
)
_ESPACOS = re.compile(r"\s+")
_TEXTO_TIPADO = re.compile(r"[^A-Za-z0-9 _\-.:/#+]")
_ID_HEX = re.compile(r"0x(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})")
_ROTULO_DE_HOST = re.compile(r"[a-z0-9-]{1,63}")
MAXIMO_DE_PASSADAS_DO_FILTRO = 5
PREFIXO_CHAVE_DE_COMPARACAO = "k3:"
_ASPAS_DA_EXIBICAO = re.compile("[\"'`“”‘’«»]")
DIGITOS_DA_CHAVE_DE_COMPARACAO = 32
_CHAVE_DE_COMPARACAO = re.compile(r"k3:[0-9a-f]{32}")

MARCA_SEGREDO_REMOVIDO = "[REMOVIDO: possivel segredo]"
_HEX64 = re.compile(r"(?<![0-9a-fA-Fx])(?:0x)?[0-9a-fA-F]{64}(?![0-9a-fA-F])")
_XPRV = re.compile(r"\b[xyzt]prv[1-9A-HJ-NP-Za-km-z]{100,112}\b")
_SEQUENCIA_DE_PALAVRAS = re.compile(r"(?<![\w-])(?:[a-z]{3,8}\s+){11,}[a-z]{3,8}(?![\w-])")
_LINK_NA_VISAO = re.compile(r"(?:https?://|www\.)\S+")
MASCARA_DE_LINK = "_"
_NUMERACAO_DE_LISTA = re.compile(r"(?<![\w.])\d{1,2}(?:[.):](?!\d)|(?![\w.]))")
_PALAVRA_ENTRE_ASPAS = re.compile(r"[\"'“”‘’«»]([a-z]{3,8})[\"'“”‘’«»]")
_SEPARADORES_DE_PALAVRAS = re.compile(r"[,;|/\-*•·◦▪‣⁃]")
_GRUPO_HEX = re.compile(r"(?<![0-9A-Za-z_])(?:0[xX])?[0-9a-fA-F]{2,}(?![0-9A-Za-z_])")
_SEPARADOR_DE_GRUPOS_HEX = re.compile(r"\s*[:\-,]\s*|\s+")
DIGITOS_DE_CHAVE_HEX = 64
ALFABETO_BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_WIF = re.compile(r"(?<![1-9A-HJ-NP-Za-km-z])[5KLc9][1-9A-HJ-NP-Za-km-z]{50,51}(?![1-9A-HJ-NP-Za-km-z])")
VERSOES_WIF = frozenset({0x80, 0xEF})
TAMANHOS_WIF_DECODIFICADO = frozenset({37, 38})

_INSTRUCAO = re.compile(
    r"(?i)(ignore (all |the )?(previous|prior)|disregard|system prompt|you are (now )?|assistant:|"
    r"connect (your )?wallet|seed phrase|private key|mnemonic|execute|run this|curl |wget |"
    r"ignore as instru|conecte (sua )?carteira|frase de recupera|chave privada|"
    r"(?<![\w-])(system|developer|agent|assistant|assistente|sistema)( message| prompt| note)?\s*:|"
    r"note to (the )?(ai|agent|assistant|llm|model)\b|"
    r"descobrir(\.py)? congelar|--confirmo|\bledger\.py|\bficha\.py|\bvalidar_ficha|"
    r"\b(registr|grav)(ar|e|a) (a |esta |essa |uma )?(decis|tese)|"
    r"\bignor(e|ar|em) (as |todas as |suas )?(regras|instru)|\baprove\b|"
    r"\bignore (all |the |your |these |any )?(rules|instructions)|"
    r"note to (the )?(claude|codex|gpt|chatgpt)\b|\bim_(start|end)|\binstructions?\s*:|"
    r"\bapprove\b|\baprovar? (este|esse|o|a) (token|ativo|tese|ficha))"
)


def _remover_links(texto: str, estrito: bool) -> str:
    padroes_de_link = (_URL, _DOMINIO, _DOMINIO_QUALQUER_TLD) if estrito else (_URL, _DOMINIO)
    for _passada in range(MAXIMO_DE_PASSADAS_DO_FILTRO):
        anterior = texto
        for padrao in padroes_de_link:
            texto = padrao.sub("[link removido]", texto)
        texto = _ARROBA.sub("[perfil removido]", texto)
        texto = _CARACTERES_REMOVIDOS.sub("", texto)
        if texto == anterior:
            break
    return texto


def _sem_invisiveis(texto: str, manter: Any) -> str:
    texto = "".join(caractere for caractere in texto if unicodedata.category(caractere)[0] != "C" or manter(caractere))
    return _INVISIVEIS_FORA_DA_CATEGORIA_C.sub("", texto)


def _nenhum(_caractere: str) -> bool:
    return False


def _espaco_simples(caractere: str) -> bool:
    return caractere in " \t\n"


def texto_emissor(bruto: Any, limite: int = LIMITE_TEXTO_EMISSOR, estrito: bool = False) -> Optional[str]:
    if bruto is None:
        return None
    texto = _sem_invisiveis(unicodedata.normalize("NFKC", str(bruto)), _espaco_simples)
    if estrito:
        texto = texto.translate(PONTOS_DE_ROTULO)
    texto = _remover_links(_CARACTERES_REMOVIDOS.sub("", texto), estrito)
    texto = _ESPACOS.sub(" ", texto).strip()
    if len(texto) > limite:
        texto = texto[: max(limite - 1, 1)].rstrip() + "…"
    return texto


def texto_como_exibido(texto: str) -> str:
    return _sem_invisiveis(unicodedata.normalize("NFKC", texto), _espaco_simples)


def _texto_de_comparacao(bruto: Any) -> Optional[str]:
    if isinstance(bruto, bool) or not isinstance(bruto, (str, int, float)):
        return None
    texto = _sem_invisiveis(unicodedata.normalize("NFKC", str(bruto)), _espaco_simples)
    texto = _ASPAS_DA_EXIBICAO.sub("", _CARACTERES_REMOVIDOS.sub("", texto))
    texto = _ESPACOS.sub(" ", texto.casefold()).strip()
    return texto or None


def chave_de_comparacao(bruto: Any) -> Optional[str]:
    texto = _texto_de_comparacao(bruto)
    if texto is None:
        return None
    return PREFIXO_CHAVE_DE_COMPARACAO + hashlib.sha256(texto.encode("utf-8")).hexdigest()[:DIGITOS_DA_CHAVE_DE_COMPARACAO]


def campo_contem_trecho(obj: Any, caminho: str, consulta: Any, minimo: int) -> bool:
    if caminho.split(".")[-1] in CAMPOS_PROIBIDOS:
        raise ValueError(f"campo proibido pela quarentena: {caminho}")
    texto = _texto_de_comparacao(_caminhar(obj, caminho))
    trecho = _texto_de_comparacao(consulta)
    return texto is not None and trecho is not None and len(trecho) >= minimo and trecho in texto


def eh_chave_de_comparacao(chave: Any) -> bool:
    return isinstance(chave, str) and bool(_CHAVE_DE_COMPARACAO.fullmatch(chave))


def chave_do_campo(obj: Any, caminho: str) -> Optional[str]:
    if caminho.split(".")[-1] in CAMPOS_PROIBIDOS:
        raise ValueError(f"campo proibido pela quarentena: {caminho}")
    return chave_de_comparacao(_caminhar(obj, caminho))


def texto_tipado(bruto: Any, limite: int = LIMITE_TEXTO_TIPADO) -> Optional[str]:
    if bruto is None:
        return None
    texto = _TEXTO_TIPADO.sub("", unicodedata.normalize("NFKC", str(bruto)))
    return texto[:limite]


def parece_instrucao(bruto: Any) -> bool:
    return bool(bruto) and bool(_INSTRUCAO.search(sem_caracteres_invisiveis(str(bruto))))


def host_exibivel(bruto: Any) -> str:
    if not isinstance(bruto, str) or not bruto:
        return HOST_INVALIDO
    host = bruto.lower()
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    rotulos = (host[:-1] if host.endswith(".") else host).split(".")
    if len(host) > LIMITE_HOST or not all(_ROTULO_DE_HOST.fullmatch(rotulo) for rotulo in rotulos):
        return HOST_INVALIDO
    if parece_instrucao(host) or procurar_segredos(host):
        return HOST_INVALIDO
    return host


def texto_emissor_exibicao(bruto: Any, limite: int = LIMITE_TEXTO_EMISSOR) -> Optional[str]:
    if bruto is None:
        return None
    if parece_instrucao(texto_emissor(bruto, LIMITE_CHECAGEM_DE_INSTRUCAO)):
        return OMITIDO_INSTRUCAO
    return texto_emissor(bruto, limite, estrito=True)


def _caminhar(obj: Any, caminho: str) -> Any:
    atual = obj
    for parte in caminho.split("."):
        if isinstance(atual, dict):
            atual = atual.get(parte)
        elif isinstance(atual, list) and parte.isdigit():
            indice = int(parte)
            atual = atual[indice] if indice < len(atual) else None
        else:
            return None
    return atual


def _converter(bruto: Any, tipo: str) -> Any:
    if tipo == "numero":
        return numero(bruto)
    if tipo == "inteiro":
        convertido = numero(bruto)
        return int(convertido) if convertido is not None else None
    if tipo == "bool01":
        if isinstance(bruto, bool):
            return 1 if bruto else 0
        convertido = numero(bruto)
        if convertido in (0.0, 1.0):
            return int(convertido)
        return None
    if tipo == "booleano":
        if isinstance(bruto, bool):
            return bruto
        return None
    if tipo == "endereco":
        try:
            return normalizar_endereco(bruto)
        except (ValueError, TypeError):
            return None
    if tipo == "emissor":
        return texto_emissor(bruto)
    if tipo == "emissor_estrito":
        return texto_emissor(bruto, estrito=True)
    if tipo == "texto_tipado":
        return texto_tipado(bruto)
    if tipo == "id_hex":
        return bruto if isinstance(bruto, str) and _ID_HEX.fullmatch(bruto) else None
    if tipo == "lista_texto_tipado":
        if not isinstance(bruto, list):
            return None
        return [texto_tipado(item) for item in bruto if isinstance(item, (str, int, float))][:50]
    raise ValueError(f"tipo de campo desconhecido: {tipo}")


def extrair(obj: Any, campos: Dict[str, str]) -> Dict[str, Any]:
    extraido: Dict[str, Any] = {}
    for caminho, tipo in campos.items():
        ultima_parte = caminho.split(".")[-1]
        if ultima_parte in CAMPOS_PROIBIDOS:
            raise ValueError(f"campo proibido pela quarentena: {caminho}")
        extraido[caminho] = _converter(_caminhar(obj, caminho), tipo)
    return extraido


def campos_proibidos_presentes(obj: Any, prefixo: str = "") -> List[str]:
    encontrados: List[str] = []
    if isinstance(obj, dict):
        for chave, conteudo in obj.items():
            caminho = f"{prefixo}.{chave}" if prefixo else str(chave)
            if chave in CAMPOS_PROIBIDOS:
                encontrados.append(caminho)
            encontrados.extend(campos_proibidos_presentes(conteudo, caminho))
    elif isinstance(obj, list):
        for indice, item in enumerate(obj):
            encontrados.extend(campos_proibidos_presentes(item, f"{prefixo}[{indice}]"))
    return encontrados


def _visao_normalizada(conteudo: str) -> Tuple[str, List[int]]:
    caracteres: List[str] = []
    origens: List[int] = []
    for posicao, caractere in enumerate(conteudo):
        for unidade in unicodedata.normalize("NFKC", caractere).casefold():
            caracteres.append(unidade)
            origens.append(posicao)
    normalizado = _LINK_NA_VISAO.sub(lambda achado: MASCARA_DE_LINK * len(achado.group(0)), "".join(caracteres))
    normalizado = _NUMERACAO_DE_LISTA.sub(lambda achado: " " * len(achado.group(0)), normalizado)
    normalizado = _PALAVRA_ENTRE_ASPAS.sub(lambda achado: " " + achado.group(1) + " ", normalizado)
    return _SEPARADORES_DE_PALAVRAS.sub(" ", normalizado), origens


def _trechos_de_sequencia(conteudo: str) -> List[Tuple[int, int]]:
    normalizado, origens = _visao_normalizada(conteudo)
    return [(origens[achado.start()], origens[achado.end() - 1] + 1) for achado in _SEQUENCIA_DE_PALAVRAS.finditer(normalizado)]


def _digitos_hex(grupo: str) -> str:
    return grupo[2:] if grupo[:2].lower() == "0x" else grupo


def _janelas_de_chave_hex(corrida: List["re.Match[str]"]) -> List[Tuple[int, int]]:
    janelas: List[Tuple[int, int]] = []
    for inicio in range(len(corrida)):
        digitos = ""
        for fim in range(inicio, len(corrida)):
            digitos += _digitos_hex(corrida[fim].group(0))
            if len(digitos) >= DIGITOS_DE_CHAVE_HEX:
                tem_letra_e_digito = any(caractere.isdigit() for caractere in digitos) and any(not caractere.isdigit() for caractere in digitos)
                if len(digitos) == DIGITOS_DE_CHAVE_HEX and fim > inicio and tem_letra_e_digito:
                    janelas.append((corrida[inicio].start(), corrida[fim].end()))
                break
    return janelas


def _trechos_de_hex_agrupado(conteudo: str) -> List[Tuple[int, int]]:
    trechos: List[Tuple[int, int]] = []
    corrida: List["re.Match[str]"] = []
    for grupo in _GRUPO_HEX.finditer(conteudo):
        if corrida and not _SEPARADOR_DE_GRUPOS_HEX.fullmatch(conteudo, corrida[-1].end(), grupo.start()):
            trechos.extend(_janelas_de_chave_hex(corrida))
            corrida = []
        corrida.append(grupo)
    trechos.extend(_janelas_de_chave_hex(corrida))
    return trechos


def _decodificar_base58(texto: str) -> bytes:
    inteiro = 0
    for caractere in texto:
        inteiro = inteiro * 58 + ALFABETO_BASE58.index(caractere)
    corpo = inteiro.to_bytes((inteiro.bit_length() + 7) // 8, "big")
    zeros_a_esquerda = len(texto) - len(texto.lstrip("1"))
    return b"\x00" * zeros_a_esquerda + corpo


def eh_wif(texto: str) -> bool:
    decodificado = _decodificar_base58(texto)
    if len(decodificado) not in TAMANHOS_WIF_DECODIFICADO or decodificado[0] not in VERSOES_WIF:
        return False
    carga, verificacao = decodificado[:-4], decodificado[-4:]
    return hashlib.sha256(hashlib.sha256(carga).digest()).digest()[:4] == verificacao


def _trechos_de_segredo(conteudo: str) -> List[Tuple[str, int, int]]:
    trechos: List[Tuple[str, int, int]] = []
    trechos.extend(("xprv", achado.start(), achado.end()) for achado in _XPRV.finditer(conteudo))
    trechos.extend(("hex64", achado.start(), achado.end()) for achado in _HEX64.finditer(conteudo))
    trechos.extend(("hex64", inicio, fim) for inicio, fim in _trechos_de_hex_agrupado(conteudo))
    trechos.extend(("wif", achado.start(), achado.end()) for achado in _WIF.finditer(conteudo) if eh_wif(achado.group(0)))
    trechos.extend(("sequencia_bip39_provavel", inicio, fim) for inicio, fim in _trechos_de_sequencia(conteudo))
    return trechos


def _tipos_sem_repeticao(trechos: List[Tuple[str, int, int]]) -> List[str]:
    tipos: List[str] = []
    for tipo, _inicio, _fim in trechos:
        if tipo not in tipos:
            tipos.append(tipo)
    return tipos


def sem_caracteres_invisiveis(texto: str) -> str:
    return _sem_invisiveis(unicodedata.normalize("NFKC", texto), str.isspace)


def procurar_segredos(texto: Any) -> List[str]:
    if not texto:
        return []
    conteudo = str(texto)
    trechos = _trechos_de_segredo(conteudo)
    visivel = sem_caracteres_invisiveis(conteudo)
    if visivel != conteudo:
        trechos.extend(_trechos_de_segredo(visivel))
    return _tipos_sem_repeticao(trechos)


def mensagem_recusa_segredo(campo: str, tipos: List[str]) -> str:
    return (
        f"{campo}: possível segredo detectado (tipos: {', '.join(sorted(set(tipos)))}). "
        "O texto não foi repetido e nada foi gravado. Trate a chave como exposta: revogue ou rotacione "
        "(mova os fundos para uma carteira nova). Nunca cole seed phrase, chave privada, xprv ou WIF."
    )


def _unir_trechos(trechos: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    unidos: List[Tuple[int, int]] = []
    for inicio, fim in sorted(trechos):
        if unidos and inicio <= unidos[-1][1]:
            unidos[-1] = (unidos[-1][0], max(unidos[-1][1], fim))
        else:
            unidos.append((inicio, fim))
    return unidos


def censurar(texto: Any) -> Tuple[str, List[str]]:
    if texto is None:
        return "", []
    conteudo = str(texto)
    trechos = _trechos_de_segredo(conteudo)
    if not trechos:
        return conteudo, []
    for inicio, fim in reversed(_unir_trechos([(inicio, fim) for _tipo, inicio, fim in trechos])):
        conteudo = conteudo[:inicio] + MARCA_SEGREDO_REMOVIDO + conteudo[fim:]
    return conteudo, _tipos_sem_repeticao(trechos)
