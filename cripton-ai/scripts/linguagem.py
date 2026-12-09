from __future__ import annotations

import re
from typing import List

from quarentena import texto_como_exibido

_SEPARADOR = r"[\s\-\u2010-\u2015\u2212\ufe58\ufe63\uff0d]"

PADROES_PROIBIDOS = (
    ("comprar", re.compile(r"(?i)\bcomprar\b")),
    ("vender", re.compile(r"(?i)\bvender\b")),
    ("garantido", re.compile(r"(?i)\bgarantid[oa]s?\b")),
    ("imperdível", re.compile(r"(?i)\bimperd[ií]ve(?:l|is)\b")),
    ("antes que suba", re.compile(r"(?i)\bantes\s+que\s+suba\b")),
    (
        "preço-alvo",
        re.compile(
            r"(?i)\b(?:pre[çc]os?|market" + _SEPARADOR + r"*cap|fdv)" + _SEPARADOR + r"*alvos?\b"
            r"|\balvos?" + _SEPARADOR + r"+de" + _SEPARADOR + r"+(?:pre[çc]os?|market" + _SEPARADOR + r"*cap|fdv)\b"
        ),
    ),
)

_CITACOES = (
    re.compile(r"“[^”]*”"),
    re.compile(r"«[^»]*»"),
    re.compile(r'"[^"\n]*"'),
    re.compile(r"`[^`\n]*`"),
)
_LINHA_CITADA = re.compile(r"(?m)^\s*>.*$")

AVISO_PADRAO = "Não é recomendação de compra ou venda. Passar nos filtros é sinal, não prova."


def remover_citacoes(texto: str) -> str:
    resultado = _LINHA_CITADA.sub("", texto)
    for padrao in _CITACOES:
        resultado = padrao.sub("", resultado)
    return resultado


def ocorrencias_proibidas(texto: str) -> List[str]:
    if not texto:
        return []
    limpo = remover_citacoes(texto_como_exibido(str(texto)))
    encontrados: List[str] = []
    for nome, padrao in PADROES_PROIBIDOS:
        encontrados.extend(nome for _ in padrao.finditer(limpo))
    return encontrados
