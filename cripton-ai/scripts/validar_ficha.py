from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any, Iterator, List, Optional, Sequence, Tuple, Union

import comum
import ficha as modelo_ficha
import linguagem
import quarentena
from ficha import CODIGO_ENTRADA, CODIGO_OK, CODIGO_VALIDACAO, ErroFicha

PROVENIENCIA_DISPENSADA_POR_PREFIXO = (
    ("horizonte_meses",),
    ("cobertura",),
    ("gate", "chamadas"),
    ("invalidacoes", "[]", "limiar"),
)
METADADOS_DE_FALHA_DO_GATE = (
    ("gate", "etapas", "G3", "brutos", "orcamento_goplus_antes"),
    ("gate", "etapas", "G3", "brutos", "code_do_cache_descartado"),
    ("gate", "etapas", "G3", "brutos", "erro_http", "status"),
    ("gate", "etapas", "G4", "brutos", "erro_http", "status"),
    ("gate", "etapas", "G5", "brutos", "erro_http", "status"),
    ("gate", "etapas", "G0", "brutos", "erro_rpc", "[]", "erro_http", "status"),
    ("gate", "etapas", "G0", "brutos", "erro_rpc", "[]", "codigo"),
)
PROVENIENCIA_DISPENSADA = PROVENIENCIA_DISPENSADA_POR_PREFIXO + METADADOS_DE_FALHA_DO_GATE
CHAVES_TEXTO_DE_TERCEIROS = frozenset(
    {
        "name",
        "symbol",
        "nome",
        "simbolo",
        "base_nome",
        "base_simbolo",
        "cotacao_simbolo",
        "simbolo_coingecko",
        "gecko_id",
        "dex_id",
        "endereco_par",
        "homonimos",
        "divergencias",
        "brutos",
        "origem_ideia",
        "decisao_investidor",
        "dominio_auditor",
    }
)
CHAVES_ID_DE_PAR = frozenset({"endereco_par", "par"})
MENSAGEM_MD_DESATUALIZADA = "(m) ficha.md desatualizada em relação a ficha.json: rode ficha.py render"
DICA_MD_DE_TEMPLATE_ANTIGO = "; a ficha.md não bate com o render atual de ficha.json (template anterior ou edição manual): rode ficha.py render"
MENSAGEM_FICHA_DIVERGE_DA_CONGELADA = "(m) ficha.json diverge da congelada.json registrada no livro: rode ledger.py verify (ficha.py render não resolve)"
MENSAGEM_SNAPSHOT_ILEGIVEL = "(n) snapshot.json ausente ou ilegível: o gate da ficha não pode ser conferido"
MENSAGEM_SNAPSHOT_DIVERGE_DO_REGISTRADO = "(n) snapshot.json mudou depois do ficha.py iniciar: o gate da ficha não pode ser conferido"
MENSAGEM_GATE_DIVERGE_DO_SNAPSHOT = "(n) gate da ficha.json diverge do gate do snapshot.json (o gate vem só do snapshot.py)"
_REGEX_HASH_MARKDOWN = re.compile(re.escape(modelo_ficha.ROTULO_HASH_MARKDOWN) + r"([0-9a-f]{16})")
MARCA_DE_INDICE_DE_LISTA = "[]"
INDICE_DE_LISTA = None
ParteDoCaminho = Union[str, int]


def eh_numero(conteudo: Any) -> bool:
    return isinstance(conteudo, (int, float)) and not isinstance(conteudo, bool)


def caminho_texto(caminho: Tuple[ParteDoCaminho, ...]) -> str:
    texto = ""
    for parte in caminho:
        if isinstance(parte, int):
            texto += f"[{parte}]"
        else:
            texto += ("." if texto else "") + parte
    return texto or "(raiz)"


def chave_final(caminho: Tuple[ParteDoCaminho, ...]) -> str:
    for parte in reversed(caminho):
        if not isinstance(parte, int):
            return parte
    return ""


def dispensado(caminho: Tuple[ParteDoCaminho, ...]) -> bool:
    return dispensado_na_estrutura(tuple(INDICE_DE_LISTA if isinstance(parte, int) else parte for parte in caminho))


def dispensado_na_estrutura(estrutura: Tuple[Optional[str], ...]) -> bool:
    for dispensa in PROVENIENCIA_DISPENSADA:
        modelo = tuple(INDICE_DE_LISTA if parte == MARCA_DE_INDICE_DE_LISTA else parte for parte in dispensa)
        if estrutura == modelo or (dispensa not in METADADOS_DE_FALHA_DO_GATE and estrutura[: len(modelo)] == modelo):
            return True
    return False


def textos(obj: Any, caminho: Tuple[ParteDoCaminho, ...] = ()) -> Iterator[Tuple[Tuple[ParteDoCaminho, ...], str]]:
    if isinstance(obj, dict):
        for chave, conteudo in obj.items():
            yield from textos(conteudo, caminho + (str(chave),))
    elif isinstance(obj, list):
        for indice, item in enumerate(obj):
            yield from textos(item, caminho + (indice,))
    elif isinstance(obj, str):
        yield caminho, obj


def eh_campo_de_hash(caminho: Tuple[ParteDoCaminho, ...]) -> bool:
    chave = chave_final(caminho).lower()
    return "hash" in chave or "sha256" in chave


def eh_campo_de_url(caminho: Tuple[ParteDoCaminho, ...]) -> bool:
    return chave_final(caminho).lower().endswith("url")


def eh_texto_de_terceiros(caminho: Tuple[ParteDoCaminho, ...]) -> bool:
    return any(parte in CHAVES_TEXTO_DE_TERCEIROS for parte in caminho) or eh_campo_de_url(caminho)


def checar_campos(dados: dict) -> List[str]:
    falhas = [f"(b) campo obrigatório ausente: {campo}" for campo in modelo_ficha.CAMPOS_OBRIGATORIOS if campo not in dados]
    identidade = dados.get("identidade")
    if isinstance(identidade, dict):
        for campo in ("asset_key", "nome", "simbolo", "fontes", "homonimos", "confirmada"):
            if campo not in identidade:
                falhas.append(f"(b) identidade sem {campo}")
    else:
        falhas.append("(b) identidade ausente")
    mercado = (dados.get("snapshot") or {}).get("mercado") if isinstance(dados.get("snapshot"), dict) else None
    if not isinstance(mercado, dict):
        falhas.append("(b) snapshot.mercado ausente")
    else:
        for campo in modelo_ficha.CAMPOS_MERCADO:
            registro = mercado.get(campo)
            if not (comum.eh_sem_dado(registro) or modelo_ficha.eh_valor_rastreavel(registro)):
                falhas.append(f"(b) snapshot.mercado.{campo} deve ser valor rastreável ou sem_dado")
    rubrica = dados.get("rubrica")
    if not isinstance(rubrica, dict):
        falhas.append("(b) rubrica ausente")
    else:
        for dimensao in modelo_ficha.DIMENSOES_RUBRICA:
            item = rubrica.get(dimensao)
            if not isinstance(item, dict) or item.get("nivel") not in modelo_ficha.NIVEIS_RUBRICA:
                falhas.append(f"(b) rubrica.{dimensao} ausente ou com nível fora de forte|neutro|fraco|sem dado")
    if not isinstance(dados.get("evento_alvo"), str) or not dados.get("evento_alvo", "").strip():
        falhas.append("(b) evento_alvo vazio")
    if dados.get("moeda_referencia") != modelo_ficha.MOEDA_REFERENCIA:
        falhas.append("(b) moeda_referencia diferente da definida em D3")
    if not isinstance(dados.get("horizonte_meses"), int) or isinstance(dados.get("horizonte_meses"), bool) or dados.get("horizonte_meses", 0) <= 0:
        falhas.append("(b) horizonte_meses inválido")
    if not modelo_ficha.data_valida(dados.get("data_revisao")):
        falhas.append("(b) data_revisao ausente ou fora do formato AAAA-MM-DD")
    if not dados.get("versao_metodologia"):
        falhas.append("(b) versao_metodologia ausente")
    if not modelo_ficha.instante_valido(dados.get("criada_em")):
        falhas.append("(b) criada_em ausente ou inválida")
    for indice, item in enumerate(dados.get("invalidacoes") or []):
        if (
            not isinstance(item, dict)
            or item.get("metrica") not in modelo_ficha.METRICAS_INVALIDACAO
            or item.get("operador") not in modelo_ficha.OPERADORES
            or not eh_numero(item.get("limiar"))
            or not modelo_ficha.data_valida(item.get("prazo"))
        ):
            falhas.append(f"(b) invalidacoes[{indice}] fora do formato (métrica, operador, limiar, prazo)")
    return falhas


def checar_numeros(dados: dict) -> List[str]:
    falhas: List[str] = []

    def caminhar(obj: Any, caminho: Tuple[ParteDoCaminho, ...], estrutura: Tuple[Optional[str], ...], com_fonte: bool) -> None:
        if isinstance(obj, dict):
            if comum.eh_sem_dado(obj) and obj.get("valor") is not None:
                falhas.append(f"(a) sem_dado com valor em {caminho_texto(caminho)}")
            proprio = bool(caminho) and modelo_ficha.tem_proveniencia(obj)
            if proprio and not modelo_ficha.instante_valido(obj.get("observed_at")):
                falhas.append(f"(a) observed_at inválido em {caminho_texto(caminho)}")
            for chave, conteudo in obj.items():
                caminhar(conteudo, caminho + (str(chave),), estrutura + (str(chave),), com_fonte or proprio)
        elif isinstance(obj, list):
            for indice, item in enumerate(obj):
                caminhar(item, caminho + (indice,), estrutura + (INDICE_DE_LISTA,), com_fonte)
        elif eh_numero(obj) and not com_fonte and not dispensado_na_estrutura(estrutura):
            falhas.append(f"(a) número sem source_url e observed_at em {caminho_texto(caminho)}")

    caminhar(dados, (), (), False)
    return falhas


def checar_vocabulario(dados: dict, markdown: Optional[str]) -> List[str]:
    falhas = []
    for caminho, texto in textos(dados):
        if eh_texto_de_terceiros(caminho) or eh_campo_de_hash(caminho):
            continue
        ocorrencias = linguagem.ocorrencias_proibidas(texto)
        if ocorrencias:
            falhas.append(f"(c) vocabulário proibido fora de citações em {caminho_texto(caminho)}: {modelo_ficha.ocorrencias_formatadas(ocorrencias)}")
    if markdown is not None:
        ocorrencias = linguagem.ocorrencias_proibidas(markdown)
        if ocorrencias:
            falha = f"(c) vocabulário proibido fora de citações em ficha.md: {modelo_ficha.ocorrencias_formatadas(ocorrencias)}"
            if markdown_difere_do_render_limpo(dados, markdown):
                falha += DICA_MD_DE_TEMPLATE_ANTIGO
            falhas.append(falha)
    return falhas


def markdown_difere_do_render_limpo(dados: dict, markdown: str) -> bool:
    try:
        atual = modelo_ficha.renderizar_markdown(dados)
    except (AttributeError, KeyError, TypeError, ValueError):
        return False
    return atual != markdown and not linguagem.ocorrencias_proibidas(atual)


def numero_de(conteudo: Any) -> Optional[float]:
    if isinstance(conteudo, dict):
        return comum.numero(conteudo.get("valor"))
    if eh_numero(conteudo):
        return comum.numero(conteudo)
    return None


def checar_cenarios(dados: dict) -> List[str]:
    registro = dados.get("cenarios")
    if registro is None:
        if dados.get("status") == modelo_ficha.STATUS_TESE:
            return ["(d) status tese sem cenários (ordem_usd e slippage_entrada)"]
        return []
    if not isinstance(registro, dict) or not isinstance(registro.get("dados"), dict):
        return ["(d) cenarios ilegível"]
    conteudo = registro["dados"]
    as_of = conteudo.get("as_of") or registro.get("observed_at")
    falhas = []
    for linha in conteudo.get("linhas") or []:
        if not isinstance(linha, dict):
            continue
        multiplo = numero_de(linha.get("multiplo"))
        if multiplo is None or multiplo < 50:
            continue
        taxa = linha.get("taxa_base")
        fonte = (taxa.get("fonte") or taxa.get("source_url")) if isinstance(taxa, dict) else None
        if not (isinstance(fonte, str) and fonte.strip()) or numero_de(taxa.get("fracao")) is None:
            falhas.append(f"(d) cenário de {multiplo:g}x sem taxa-base com fonte")
            continue
        disponivel = taxa.get("available_at")
        if disponivel and as_of and not (modelo_ficha.anterior(disponivel, as_of) or disponivel == as_of):
            falhas.append(f"(d) taxa-base do cenário de {multiplo:g}x disponível depois do as_of")
    for chave in ("ordem_usd", "slippage_entrada"):
        if chave not in conteudo:
            falhas.append(f"(d) cenários sem {chave}")
    return falhas


def checar_d5(dados: dict) -> List[str]:
    d5 = dados.get("d5")
    if not isinstance(d5, dict):
        return ["(e) D5 ausente (ordem de referência e limite de perda)"]
    falhas = []
    ordem = d5.get("ordem_referencia_usd")
    ordem_valor = comum.numero(ordem.get("valor")) if modelo_ficha.eh_valor_rastreavel(ordem) else None
    if ordem_valor is None or ordem_valor <= 0:
        falhas.append("(e) D5 sem ordem de referência válida")
    limite = d5.get("limite_perda_pct")
    limite_valor = comum.numero(limite.get("valor")) if modelo_ficha.eh_valor_rastreavel(limite) else None
    if limite_valor is None or not (0 < limite_valor <= 100):
        falhas.append("(e) D5 sem limite de perda válido")
    return falhas


def checar_ordem(dados: dict) -> List[str]:
    falhas = []
    for campo in ("contratese_em", "tese_em", "status_em"):
        if dados.get(campo) is not None and not modelo_ficha.instante_valido(dados.get(campo)):
            falhas.append(f"(f) {campo} inválido")
    if dados.get("tese") or dados.get("tese_em"):
        if not dados.get("contratese") or not dados.get("contratese_em"):
            falhas.append("(f) tese sem contratese anterior")
        elif not modelo_ficha.anterior(dados.get("contratese_em"), dados.get("tese_em")):
            falhas.append("(f) contratese_em não é anterior a tese_em")
    return falhas


def checar_status(dados: dict) -> List[str]:
    status = dados.get("status")
    if status not in modelo_ficha.STATUS_VALIDOS:
        return ["(h) status fora de rascunho|tese|sem tese|não investigável"]
    falhas = []
    pendentes = modelo_ficha.pendencias_gate(dados)
    if status in (modelo_ficha.STATUS_TESE, modelo_ficha.STATUS_SEM_TESE) and pendentes:
        falhas.append("(h) flag crítica sem explicação exige não investigável: " + ", ".join(pendentes))
    if status == modelo_ficha.STATUS_TESE:
        for falta in modelo_ficha.requisitos_tese_faltantes(dados):
            falhas.append(f"(h) status tese sem requisito: {falta}")
    if status in modelo_ficha.STATUS_FINAIS and not dados.get("status_em"):
        falhas.append("(h) status final sem status_em")
    if dados.get("decisao_investidor") and status not in modelo_ficha.STATUS_FINAIS:
        falhas.append("(h) decisão do investidor registrada com ficha em rascunho")
    probabilidade = dados.get("p")
    if probabilidade is not None:
        valor_p = comum.numero(probabilidade.get("valor")) if modelo_ficha.eh_valor_rastreavel(probabilidade) else None
        if valor_p is None or not (0 <= valor_p <= 1):
            falhas.append("(h) p fora de 0..1 ou sem origem")
    return falhas


def eh_id_de_par_da_api(caminho: Tuple[ParteDoCaminho, ...], texto: str) -> bool:
    return chave_final(caminho) in CHAVES_ID_DE_PAR and quarentena.extrair({"id": texto}, {"id": "id_hex"})["id"] is not None


def checar_segredos(dados: dict, markdown: Optional[str]) -> List[str]:
    falhas = []
    for caminho, texto in textos(dados):
        if eh_campo_de_hash(caminho) or eh_id_de_par_da_api(caminho, texto):
            continue
        alvo = modelo_ficha.sem_hashes_de_transacao(texto) if eh_campo_de_url(caminho) else texto
        tipos = quarentena.procurar_segredos(alvo)
        if tipos:
            falhas.append(f"(i) possível segredo em {caminho_texto(caminho)} (tipos: {', '.join(tipos)})")
    if markdown is not None:
        tipos = quarentena.procurar_segredos(modelo_ficha.sem_hashes_de_transacao(markdown))
        if tipos:
            falhas.append(f"(i) possível segredo em ficha.md (tipos: {', '.join(tipos)})")
    return falhas


def valor_presente(conteudo: Any) -> bool:
    if isinstance(conteudo, dict):
        return not comum.eh_sem_dado(conteudo) and comum.numero(conteudo.get("valor")) is not None
    return eh_numero(conteudo)


def tem_brl(obj: Any) -> bool:
    if isinstance(obj, dict):
        for chave, conteudo in obj.items():
            if "brl" in str(chave).lower() and valor_presente(conteudo):
                return True
            if tem_brl(conteudo):
                return True
    elif isinstance(obj, list):
        return any(tem_brl(item) for item in obj)
    return False


def cambios(obj: Any) -> List[dict]:
    encontrados = []
    if isinstance(obj, dict):
        for chave, conteudo in obj.items():
            if chave == "cambio" and isinstance(conteudo, dict):
                encontrados.append(conteudo)
            encontrados.extend(cambios(conteudo))
    elif isinstance(obj, list):
        for item in obj:
            encontrados.extend(cambios(item))
    return encontrados


def data_ou_instante(conteudo: Any) -> bool:
    return modelo_ficha.data_valida(conteudo) or modelo_ficha.instante_valido(conteudo)


def checar_cambio(dados: dict) -> List[str]:
    if not tem_brl(dados):
        return []
    validos = [item for item in cambios(dados) if data_ou_instante(item.get("data_pedida")) and data_ou_instante(item.get("data_efetiva"))]
    if not validos:
        return ["(j) valores em BRL sem câmbio com data_pedida e data_efetiva"]
    return []


def checar_campos_proibidos(dados: dict) -> List[str]:
    return [f"(k) campo proibido pela quarentena: {caminho}" for caminho in quarentena.campos_proibidos_presentes(dados)]


def checar_evidencias(dados: dict) -> List[str]:
    evidencias = dados.get("evidencias")
    if not isinstance(evidencias, list) or not evidencias:
        return ["(l) evidências ausentes"]
    falhas = []
    identificadores = set()
    for indice, item in enumerate(evidencias):
        if not isinstance(item, dict):
            falhas.append(f"(l) evidencias[{indice}] ilegível")
            continue
        identificador = item.get("id")
        if identificador in identificadores:
            falhas.append(f"(l) evidência duplicada: {identificador}")
        identificadores.add(identificador)
        if item.get("tipo") not in modelo_ficha.TIPOS_EVIDENCIA:
            falhas.append(f"(l) evidência {identificador} com tipo fora de snapshot|gate|fonte_primaria|fonte_secundaria")
        if not modelo_ficha.tem_proveniencia(item):
            falhas.append(f"(l) evidência {identificador} sem source_url e observed_at")
    referencias: List[Tuple[str, Any]] = []
    mecanismo = dados.get("mecanismo_valor")
    if isinstance(mecanismo, dict):
        referencias.append(("mecanismo_valor", mecanismo.get("evidence_id")))
    for indice, item in enumerate(dados.get("catalisadores") or []):
        referencias.append((f"catalisadores[{indice}]", item.get("evidence_id") if isinstance(item, dict) else None))
        if not isinstance(item, dict) or not item.get("evidence_id"):
            falhas.append(f"(l) catalisadores[{indice}] sem evidence_id")
    for indice, item in enumerate(dados.get("riscos") or []):
        if isinstance(item, dict):
            referencias.append((f"riscos[{indice}]", item.get("evidence_id")))
    rubrica = dados.get("rubrica") if isinstance(dados.get("rubrica"), dict) else {}
    for dimensao, item in rubrica.items():
        if isinstance(item, dict):
            referencias.append((f"rubrica.{dimensao}", item.get("evidence_id")))
            if item.get("nivel") not in (None, "sem dado") and not item.get("evidence_id"):
                falhas.append(f"(l) rubrica.{dimensao} com nível sem evidence_id")
    contratese = dados.get("contratese")
    if isinstance(contratese, dict):
        for indice, objecao in enumerate(contratese.get("objecoes") or []):
            referencias.append((f"contratese.objecoes[{indice}]", objecao.get("evidence_id") if isinstance(objecao, dict) else None))
            if not isinstance(objecao, dict) or not objecao.get("evidence_id"):
                falhas.append(f"(l) contratese.objecoes[{indice}] sem evidence_id")
    explicacoes = dados.get("explicacoes_gate") if isinstance(dados.get("explicacoes_gate"), dict) else {}
    for codigo in sorted(explicacoes):
        referencias.append((f"explicacoes_gate.{codigo}", modelo_ficha.evidencia_da_explicacao(explicacoes[codigo])))
    for campo, identificador in referencias:
        if identificador and identificador not in identificadores:
            falhas.append(f"(l) {campo} aponta para evidência inexistente")
    for codigo in modelo_ficha.explicacoes_sem_fonte_primaria(dados):
        falhas.append(f"(l) explicacoes_gate.{codigo} sem evidence_id de evidência fonte_primaria registrada (snapshot e gate não servem)")
    falhas += checar_auditorias(dados)
    return falhas


def checar_auditorias(dados: dict) -> List[str]:
    categorizadas = [item for item in dados.get("evidencias") or [] if isinstance(item, dict) and "categoria" in item]
    if not categorizadas:
        return []
    falhas = []
    registros: Optional[List[dict]] = None
    try:
        registros = modelo_ficha.registros_lista_auditores()
    except ErroFicha as erro:
        falhas.append(f"(l) {erro.mensagem}")
    for item in categorizadas:
        identificador = item.get("id")
        if item.get("categoria") not in modelo_ficha.CATEGORIAS_EVIDENCIA or item.get("tipo") != modelo_ficha.TIPO_FONTE_PRIMARIA:
            falhas.append(f"(l) evidência {identificador} com categoria fora da lista (só fonte_primaria aceita a categoria auditoria)")
            continue
        if modelo_ficha.normalizar_contrato(item.get("contrato")) != (item.get("contrato"), item.get("contrato_tipo")):
            falhas.append(f"(l) evidência {identificador} (auditoria) sem contrato no formato endereço 0x com 40 hex ou commit com 7 a 40 hex")
        elif modelo_ficha.contrato_fora_do_ativo(dados, item.get("contrato"), item.get("contrato_tipo")):
            falhas.append(f"(l) evidência {identificador} (auditoria) de um endereço que não é o do ativo da ficha nem uma implementação registrada no gate")
        dominio = item.get("dominio_auditor")
        if modelo_ficha.normalizar_dominio(dominio) != dominio:
            falhas.append(f"(l) evidência {identificador} (auditoria) sem domínio do auditor válido")
            continue
        if modelo_ficha.dominio_coberto(modelo_ficha.host_da_url(item.get("source_url")), [dominio]) != dominio:
            falhas.append(f"(l) evidência {identificador} (auditoria) com URL fora do domínio do auditor ou com userinfo")
        if registros is None:
            continue
        versao = modelo_ficha.dominios_da_lista(registros, item.get("lista_auditores_hash")) if isinstance(item.get("lista_auditores_hash"), str) else None
        registro_da_versao = next((registro for registro in registros if isinstance(registro, dict) and registro.get("hash") == item.get("lista_auditores_hash")), None)
        if versao is None or registro_da_versao is None or registro_da_versao.get("seq") != item.get("lista_auditores_seq"):
            falhas.append(f"(l) evidência {identificador} (auditoria) cita uma versão da lista de auditores que não existe no registro")
        elif dominio not in versao:
            falhas.append(f"(l) evidência {identificador} (auditoria) com domínio fora da lista de auditores na versão registrada")
    return falhas


def checar_markdown(dados: dict, markdown: Optional[str]) -> List[str]:
    if markdown is None:
        return ["(m) ficha.md ausente: rode ficha.py render"]
    achado = _REGEX_HASH_MARKDOWN.search(markdown)
    if not achado or achado.group(1) != modelo_ficha.hash_conteudo(dados):
        return [MENSAGEM_MD_DESATUALIZADA]
    falhas = []
    for rotulo in (quarentena.ROTULO_EMISSOR, modelo_ficha.ROTULO_GATE, "impacto fiscal: " + modelo_ficha.IMPACTO_FISCAL):
        if rotulo not in markdown:
            falhas.append(f"(m) ficha.md sem o rótulo \"{rotulo}\"")
    return falhas


def validar_conteudo(dados: dict, markdown: Optional[str]) -> List[str]:
    falhas: List[str] = []
    falhas += checar_numeros(dados)
    falhas += checar_campos(dados)
    falhas += checar_vocabulario(dados, markdown)
    falhas += checar_cenarios(dados)
    falhas += checar_d5(dados)
    falhas += checar_ordem(dados)
    if dados.get("impacto_fiscal") != modelo_ficha.IMPACTO_FISCAL:
        falhas.append("(g) impacto_fiscal deve ser \"não calculado\"")
    falhas += checar_status(dados)
    falhas += checar_segredos(dados, markdown)
    falhas += checar_cambio(dados)
    falhas += checar_campos_proibidos(dados)
    falhas += checar_evidencias(dados)
    falhas += checar_markdown(dados, markdown)
    return falhas


def checar_gate_do_snapshot(ficha_id: str, dados: dict) -> List[str]:
    caminho = modelo_ficha.arquivo_da_ficha(ficha_id, "snapshot.json")
    try:
        snapshot = comum.ler_json(caminho)
    except (OSError, ValueError):
        return [MENSAGEM_SNAPSHOT_ILEGIVEL]
    if not isinstance(snapshot, dict):
        return [MENSAGEM_SNAPSHOT_ILEGIVEL]
    falhas = []
    registro_snapshot = dados.get("snapshot") if isinstance(dados.get("snapshot"), dict) else {}
    if registro_snapshot.get("arquivo_sha256") != comum.sha256_arquivo(caminho):
        falhas.append(MENSAGEM_SNAPSHOT_DIVERGE_DO_REGISTRADO)
    if comum.json_canonico(modelo_ficha.copiar_gate(snapshot)) != comum.json_canonico(dados.get("gate")):
        falhas.append(MENSAGEM_GATE_DIVERGE_DO_SNAPSHOT)
    return falhas


def checar_gate_da_ficha_pendente(ficha_id: str, dados: dict) -> List[str]:
    if modelo_ficha.esta_congelada(ficha_id):
        return []
    return checar_gate_do_snapshot(ficha_id, dados)


def falhas_que_barram_pelo_gate(ficha_id: str, dados: dict) -> List[str]:
    return checar_numeros({"gate": dados.get("gate")}) + checar_gate_da_ficha_pendente(ficha_id, dados)


def orientacao_se_barrada(ficha_id: str, dados: Any, falhas: Sequence[str]) -> Optional[str]:
    if not isinstance(dados, dict):
        return None
    barrantes = set(falhas_que_barram_pelo_gate(ficha_id, dados))
    return orientacao_da_ficha_barrada(dados) if any(falha in barrantes for falha in falhas) else None


def orientacao_da_ficha_barrada(dados: dict) -> str:
    asset_key = dados.get("asset_key") if isinstance(dados.get("asset_key"), str) else "<asset_key>"
    return (
        "ficha barrada pelo gate: ela fica fora do livro e não se edita ficha.json à mão. "
        f"Colete um snapshot novo (snapshot.py coletar {asset_key}) e abra outra ficha com o ficha_id que ele mostrar"
    )


def diverge_da_congelada(ficha_id: str) -> bool:
    if not modelo_ficha.esta_congelada(ficha_id):
        return False
    try:
        _congelada, divergente = modelo_ficha.carregar_para_leitura(ficha_id)
    except ErroFicha:
        return True
    return divergente


def validar(ficha_id: str) -> Tuple[bool, List[str]]:
    identificador = modelo_ficha.validar_ficha_id(ficha_id)
    modelo_ficha.conferir_protocolo_da_ficha()
    caminho = modelo_ficha.arquivo_da_ficha(identificador, "ficha.json")
    if not caminho.exists():
        return False, ["ficha.json ausente"]
    try:
        dados = comum.ler_json(caminho)
    except (OSError, ValueError):
        return False, ["ficha.json ilegível"]
    if not isinstance(dados, dict):
        return False, ["ficha.json ilegível"]
    caminho_md = modelo_ficha.arquivo_da_ficha(identificador, "ficha.md")
    markdown = caminho_md.read_text(encoding="utf-8") if caminho_md.exists() else None
    falhas = validar_conteudo(dados, markdown) + checar_gate_da_ficha_pendente(identificador, dados)
    if diverge_da_congelada(identificador):
        falhas = [falha for falha in falhas if falha != MENSAGEM_MD_DESATUALIZADA] + [MENSAGEM_FICHA_DIVERGE_DA_CONGELADA]
    if dados.get("ficha_id") != identificador:
        falhas.append("(b) ficha_id diferente do nome da pasta")
    return not falhas, falhas


def dados_da_ficha(ficha_id: str) -> Any:
    try:
        return comum.ler_json(modelo_ficha.arquivo_da_ficha(ficha_id, "ficha.json"))
    except (OSError, ValueError):
        return None


def listar_fichas() -> List[str]:
    pasta = comum.raiz_dados() / "fichas"
    if not pasta.is_dir():
        return []
    return sorted(item.name for item in pasta.iterdir() if (item / "ficha.json").exists())


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="validar_ficha.py",
        description="Valida fichas: números com fonte e data, campos obrigatórios, vocabulário, cenários 50x/100x, D5, ordem contratese/tese, impacto fiscal, status (com conteúdo mínimo da tese), segredos, câmbio, evidências citadas, auditorias e gate conferido contra o snapshot.",
    )
    parser.add_argument("ficha_id", nargs="?")
    parser.add_argument("--todas", action="store_true", help="valida todas as fichas em data/fichas")
    parser.add_argument("--json", action="store_true", help="saída em JSON")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = construir_parser().parse_args(argv)
    if bool(args.todas) == bool(args.ficha_id):
        print("informe um ficha_id ou --todas", file=sys.stderr)
        return CODIGO_ENTRADA
    try:
        alvos = listar_fichas() if args.todas else [modelo_ficha.validar_ficha_id(args.ficha_id)]
        resultados = {alvo: validar(alvo) for alvo in alvos}
    except ErroFicha as erro:
        print(erro.mensagem, file=sys.stderr)
        return erro.codigo
    except ValueError as erro:
        print(f"configuração inválida: {erro}", file=sys.stderr)
        return CODIGO_ENTRADA
    if args.json:
        print(json.dumps({alvo: {"ok": ok, "falhas": falhas} for alvo, (ok, falhas) in resultados.items()}, ensure_ascii=False, indent=1, sort_keys=True))
    else:
        if not resultados:
            print("Nenhuma ficha encontrada.")
        for alvo, (ok, falhas) in resultados.items():
            if ok:
                print(f"ficha {alvo}: ok")
            else:
                print(f"ficha {alvo}: {len(falhas)} falha(s)")
                for falha in falhas:
                    print(f"- {falha}")
                orientacao = orientacao_se_barrada(alvo, dados_da_ficha(alvo), falhas)
                if orientacao:
                    print(orientacao)
    return CODIGO_OK if all(ok for ok, _falhas in resultados.values()) else CODIGO_VALIDACAO


if __name__ == "__main__":
    raise SystemExit(main())
