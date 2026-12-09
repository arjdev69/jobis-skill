from __future__ import annotations

import json
import unittest
import urllib.parse
import urllib.request
import urllib.response
from typing import Any, Callable, Dict, List, Optional
from unittest import mock

import apoio
import test_decisoes_ficha_f6 as ficha_f6
import test_decisoes_gate_f as gate_f
import test_decisoes_integracao_f as integracao_f
import test_descobrir
import test_documentacao_g3h_fechamento as g3h_fechamento
import test_gate

import comum
import descobrir
import gate
import http_util
import linguagem
import protocolo as protocolo_descoberta
import validar_ficha

LOCATION_MALFORMADO = "https://[desvio.invalid/x"
LOCATION_COLCHETE_COM_NOME = "https://[desvio.invalid]/x"
HOST_DO_COLCHETE = "desvio.invalid"
DESTINO_EM_OUTRO_HOST_DA_ALLOWLIST = "https://api.honeypot.is/v2/desvio-sintetico"
DETALHE_FIXO = http_util.DETALHE_REDIRECIONAMENTO_COM_DESTINO_INVALIDO
CORPO_DO_308 = b"corpo-sintetico-do-308"
URLLIB_SEGUE_308 = hasattr(urllib.request.HTTPRedirectHandler, "http_error_308")
INICIO_G3J_NA_SKILL = "- **G3j**"
INICIO_G3J_NA_REFERENCIA = "- Redirecionamento com Location que o `urllib` não consegue interpretar (G3j)"
INICIO_VALORES_RASTREAVEIS = "Números que não são dado observado ficam fora dessa regra"
TRECHO_GENERALIZADO_NA_SKILL = "no gate, `NV_ERRO_REDE` reavaliável (no G3"
TRECHO_ETAPAS_COM_NV_ERRO_REDE = "`NV_ERRO_REDE` reavaliável no G3, no G4 e no G0 (no G3, 1 chamada descontada do orçamento GoPlus)"
TRECHO_G5_NA_SKILL = "no G5, falha de rede do Sourcify: `NV_SOURCIFY` derivado de rede (G3c), ou G5 `ok` quando o GoPlus deu `is_open_source` 1"
TRECHO_PROXY = "no proxy, o resultado de qualquer falha de RPC (`NV_PROXY_ADMIN_DESCONHECIDO` no `descobrir`, `requer_explicacao:proxy_admin_desconhecido` no `investigar`)"
TRECHO_TOKEN_PAIRS_NA_SKILL = "no `token-pairs/v1` do estágio `gate`, `NV_LIQUIDEZ` com a marca de falha de rede, reavaliável"
TRECHO_308_NA_SKILL = "Vale para 301, 302, 303 e 307 e, a partir do 3.11, para o 308; no 3.9, que a skill usa, o 308 não é seguido e continua `ErroHttp` 308, com o começo da resposta no detalhe."
TRECHO_COLCHETE_NA_G3H = (
    "Se o `urllib` lê um host entre colchetes que não é IP (`https://[desvio.invalid]/x`) como nome de host, como o 3.9.6, o caso é desta regra; "
    "se o recusa, como o 3.13, levanta `ValueError` no tratamento do redirecionamento e o Location cai na G3j (item seguinte): "
    "no G3 e no G4, `NV_ERRO_REDE` reavaliável no lugar de `NV_HOST_NAO_PERMITIDO`."
)
TRECHO_G5_COM_A_FONTE_DO_GOPLUS = "`gate.etapas.G5.brutos.is_open_source_goplus` é valor rastreável com a URL e o `observed_at` da resposta do GoPlus (nulo quando o GoPlus não devolveu o campo: sem resposta, com code diferente de 1, sem o endereço ou sem o campo; ausente quando o Sourcify verificou o código)"
TRECHOS_G5_ANTIGOS = ("o G5 sem resposta com o GoPlus respondido", "o G5 sem resposta quando o GoPlus devolveu `is_open_source` 0 ou 1", "Três falhas ainda deixam dado do ativo sem fonte")
ERRO_HTTP_DO_DESTINO_INVALIDO = {"tipo": "ErroHttp", "status": 302, "detalhe": DETALHE_FIXO}


def skill_da_g3j() -> str:
    return g3h_fechamento.linha_que_comeca_com(apoio.RAIZ_SKILL / "SKILL.md", INICIO_G3J_NA_SKILL)


def referencia_da_g3j() -> str:
    return g3h_fechamento.linha_que_comeca_com(apoio.RAIZ_SKILL / "references" / "descoberta.md", INICIO_G3J_NA_REFERENCIA)


def urllib_le_colchete_com_nome() -> bool:
    try:
        return urllib.parse.urlsplit(LOCATION_COLCHETE_COM_NOME).hostname == HOST_DO_COLCHETE
    except ValueError:
        return False


class RedeQueDesviaOProxy(gate_f.RedeFalsa):
    def __init__(self, respostas: List[Dict[str, Any]], destino: str):
        super().__init__(respostas, {}, {})
        self.destino = destino
        self.desviados: List[str] = []

    def https_open(self, pedido: urllib.request.Request) -> urllib.response.addinfourl:
        if pedido.data and json.loads(pedido.data.decode("utf-8")).get("method") == "eth_getStorageAt":
            self.desviados.append(pedido.full_url)
            return gate_f.resposta_http(pedido.full_url, 302, b"", {"Location": self.destino, "Content-Length": "0"})
        return super().https_open(pedido)


class RedeDeUmaResposta(urllib.request.BaseHandler):
    handler_order = 50

    def __init__(self, codigo: int, location: str, corpo: bytes = b""):
        self.codigo = codigo
        self.location = location
        self.corpo = corpo
        self.pedidos: List[str] = []

    def https_open(self, pedido: urllib.request.Request) -> urllib.response.addinfourl:
        self.pedidos.append(pedido.full_url)
        return gate_f.resposta_http(pedido.full_url, self.codigo, self.corpo, {"Location": self.location})


def cliente_de_uma_resposta(codigo: int, location: str, corpo: bytes = b"") -> http_util.Cliente:
    cliente = http_util.Cliente(hosts_permitidos=http_util.HOSTS_DESCOBERTA, usar_cache=False, guardar_bruto=False, dormir=lambda _segundos: None)
    cliente._opener.add_handler(RedeDeUmaResposta(codigo, location, corpo))
    return cliente


class TesteG3jNaSkillPorEtapaDoGate(gate_f.CasoGateF):
    def test_sourcify_com_location_malformado_e_falha_de_rede_do_g5_e_nao_nv_erro_rede(self):
        for aberto, veredito, nao_verificado in (("1", gate.VEREDITO_APROVADO, []), ("0", gate.VEREDITO_NAO_VERIFICADO, [gate.NV_SOURCIFY])):
            for modo in gate.MODOS:
                with self.subTest(is_open_source=aberto, modo=modo):
                    cenario = test_gate.Cenario()
                    cenario.goplus["is_open_source"] = aberto
                    resultado = self.rodar_na_rede_falsa(cenario, {gate.url_sourcify(cenario.rede, cenario.endereco): (302, LOCATION_MALFORMADO)}, modo=modo)
                    self.assertEqual((resultado["veredito"], resultado["nao_verificado"]), (veredito, nao_verificado))
                    self.assertNotIn(gate.NV_ERRO_REDE, resultado["nao_verificado"])
                    self.assertEqual(resultado["etapas"]["G5"]["brutos"]["erro_http"], ERRO_HTTP_DO_DESTINO_INVALIDO)
                    if nao_verificado:
                        self.assertEqual(resultado["nv_transitorios"], {gate.NV_SOURCIFY: gate.ORIGEM_SOURCIFY_SEM_RESPOSTA_POR_REDE})
                        self.assertIs(descobrir.nv_reavaliavel(resultado), True)
                    else:
                        self.assertEqual(resultado["etapas"]["G5"]["estado"], gate.ESTADO_OK)
        self.assertIn(TRECHO_G5_NA_SKILL, skill_da_g3j())

    def test_proxy_com_location_malformado_tem_o_resultado_de_qualquer_falha_de_rpc(self):
        for modo in gate.MODOS:
            for destino in (LOCATION_MALFORMADO, DESTINO_EM_OUTRO_HOST_DA_ALLOWLIST):
                with self.subTest(modo=modo, destino=destino):
                    cenario = test_gate.Cenario()
                    cenario.goplus["is_proxy"] = "1"
                    cliente = http_util.Cliente(hosts_permitidos=http_util.HOSTS_DESCOBERTA, usar_cache=False, guardar_bruto=False, dormir=lambda _segundos: None)
                    rede = RedeQueDesviaOProxy(cenario.respostas(), destino)
                    cliente._opener.add_handler(rede)
                    resultado = self.rodar(cenario, modo, orcamento={"goplus": 25}, cliente=cliente)
                    self.assertEqual(rede.inesperados, [])
                    self.assertTrue(rede.desviados)
                    erro_rpc = resultado["etapas"]["G3"]["brutos"]["proxy"]["erro_rpc"]
                    self.assertEqual([(item["erro"], item["erro_http"]["status"]) for item in erro_rpc], [("ErroHttp", 302)] * len(erro_rpc))
                    self.assertNotIn(gate.NV_ERRO_REDE, resultado["nao_verificado"])
                    if modo == gate.MODO_DESCOBRIR:
                        self.assertEqual(resultado["nao_verificado"], [gate.NV_PROXY_ADMIN_DESCONHECIDO])
                        self.assertIs(descobrir.nv_reavaliavel(resultado), False)
                    else:
                        self.assertEqual((resultado["veredito"], resultado["requer_explicacao"]), (gate.VEREDITO_APROVADO, [gate.R_PROXY_ADMIN_DESCONHECIDO]))
        for texto in (skill_da_g3j(), referencia_da_g3j()):
            self.assertIn(TRECHO_PROXY, texto)

    def test_colchete_com_nome_segue_o_que_o_urllib_le_e_a_referencia_da_g3h_diz_isso(self):
        cenario = test_gate.Cenario()
        resultado = self.rodar_na_rede_falsa(cenario, {gate.url_goplus(cenario.rede, cenario.endereco): (302, LOCATION_COLCHETE_COM_NOME)})
        g3 = resultado["etapas"]["G3"]
        if urllib_le_colchete_com_nome():
            self.assertEqual(resultado["nao_verificado"], [gate.NV_HOST_NAO_PERMITIDO])
            self.assertEqual((g3["brutos"]["erro_http"]["tipo"], g3["brutos"]["erro_http"]["host_destino"]), ("RedirecionamentoForaDaAllowlist", HOST_DO_COLCHETE))
        else:
            self.assertEqual(resultado["nao_verificado"], [gate.NV_ERRO_REDE])
            self.assertEqual(g3["brutos"]["erro_http"], ERRO_HTTP_DO_DESTINO_INVALIDO)
            self.assertIs(descobrir.nv_reavaliavel(resultado), True)
        g3h = g3h_fechamento.referencia_da_g3h()
        self.assertIn(TRECHO_COLCHETE_NA_G3H, g3h)
        self.assertEqual(linguagem.ocorrencias_proibidas(g3h), [])


class TesteColcheteComNomeNoCliente(gate_f.SemRedeReal, apoio.CasoComDados):
    def test_o_cliente_segue_o_que_o_urllib_le(self):
        cliente = cliente_de_uma_resposta(302, LOCATION_COLCHETE_COM_NOME)
        with self.assertRaises(http_util.ErroHttp) as contexto:
            cliente.get_json(gate_f.URL_ORIGEM)
        erro = contexto.exception
        if urllib_le_colchete_com_nome():
            self.assertIsInstance(erro, http_util.RedirecionamentoForaDaAllowlist)
            self.assertEqual(erro.host_destino, HOST_DO_COLCHETE)
        else:
            self.assertIs(type(erro), http_util.ErroHttp)
            self.assertEqual((erro.status, erro.detalhe), (302, DETALHE_FIXO))
        registro = cliente.estatisticas()[urllib.parse.urlparse(gate_f.URL_ORIGEM).hostname]
        self.assertEqual((registro["chamadas"], registro["erros"]), (1, 1))


class TesteO308DaG3jNaSkill(gate_f.SemRedeReal, apoio.CasoComDados):
    @unittest.skipIf(URLLIB_SEGUE_308, "o urllib desta versão segue o 308")
    def test_308_com_location_malformado_mantem_o_comeco_da_resposta_no_detalhe(self):
        cliente = cliente_de_uma_resposta(308, LOCATION_MALFORMADO, CORPO_DO_308)
        with self.assertRaises(http_util.ErroHttp) as contexto:
            cliente.get_json(gate_f.URL_ORIGEM)
        erro = contexto.exception
        self.assertIs(type(erro), http_util.ErroHttp)
        self.assertEqual((erro.status, erro.url, erro.detalhe), (308, gate_f.URL_ORIGEM, CORPO_DO_308.decode("utf-8")))

    def test_a_skill_delimita_os_codigos_e_as_etapas(self):
        skill = skill_da_g3j()
        for trecho in (TRECHO_308_NA_SKILL, TRECHO_ETAPAS_COM_NV_ERRO_REDE, TRECHO_G5_NA_SKILL, TRECHO_PROXY, TRECHO_TOKEN_PAIRS_NA_SKILL):
            self.assertIn(trecho, skill)
        self.assertNotIn(TRECHO_GENERALIZADO_NA_SKILL, skill)
        self.assertIn(TRECHO_ETAPAS_COM_NV_ERRO_REDE, referencia_da_g3j())
        for texto in (skill, referencia_da_g3j()):
            self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])


class TesteTokenPairsDaG3jNoEstagioGate(gate_f.SemRedeReal, test_descobrir.BaseDescoberta):
    rodar_tudo = integracao_f.TesteG3hDoClienteRealAoEstagioGate.rodar_tudo
    fila_por_rede = integracao_f.TesteG3hDoClienteRealAoEstagioGate.fila_por_rede

    def setUp(self) -> None:
        super().setUp()
        self.respostas = test_descobrir.manifesto_ponta_a_ponta(protocolo_descoberta.carregar()[0])

    def test_token_pairs_com_location_malformado_fica_nv_liquidez_reavaliado(self):
        _saida, controle, _criados, rede = self.rodar_tudo()
        chave = self.fila_por_rede(controle)["base"]
        rede_token, endereco = comum.separar_asset_key(chave)
        url = next(pedido for pedido in rede.pedidos if "/token-pairs/v1/" in pedido and endereco in pedido.lower())
        _saida, gate_ck, _criados, rede = self.rodar_tudo({url: (302, LOCATION_MALFORMADO)})
        resultado = gate_ck["resultados"][chave]
        self.assertEqual(rede_token, "base")
        self.assertEqual(resultado["nao_verificado"], [gate.NV_LIQUIDEZ])
        self.assertIs(resultado["falha_de_rede_token_pairs"], True)
        self.assertEqual((resultado["erro_http"]["tipo"], resultado["erro_http"]["status"]), ("ErroHttp", 302))
        self.assertEqual(gate_ck["reavaliados"], [chave])
        self.assertEqual(rede.pedidos.count(url), 2)
        self.assertIn(TRECHO_TOKEN_PAIRS_NA_SKILL, skill_da_g3j())


def cenario_com(envelope: Optional[Dict[str, Any]] = None, aberto: Optional[str] = None) -> Callable[..., test_gate.Cenario]:
    def fabricar(rede: str = "ethereum") -> test_gate.Cenario:
        cenario = test_gate.Cenario(rede=rede)
        if envelope is not None:
            cenario.envelope_goplus = envelope
        if aberto is not None:
            cenario.goplus["is_open_source"] = aberto
        return cenario

    return fabricar


class TesteG5SemRespostaNaFicha(ficha_f6.CasoFichaComFalhaNoGate):
    def coletar_com_sourcify_em_503(self, fabricar: Callable[..., test_gate.Cenario]) -> str:
        with mock.patch.object(ficha_f6, "Cenario", fabricar):
            return self.coletar_com_falhas(lambda c: {gate.url_sourcify(c.rede, c.endereco): (0, ficha_f6.falha_de_status(503))})

    def assert_g5_sem_resposta(self, ficha_id: str, aberto: Optional[int]) -> None:
        g3 = self.etapa(ficha_id, "G3")
        g5 = self.etapa(ficha_id, "G5")
        self.assertIsNone(g5["observed_at"])
        self.assertEqual(g5["brutos"]["erro_http"]["status"], 503)
        esperado = None if aberto is None else {"valor": aberto, "source_url": g3["source_url"], "observed_at": g3["observed_at"]}
        self.assertEqual(g5["brutos"]["is_open_source_goplus"], esperado)

    def test_goplus_com_code_2_nao_barra(self):
        ficha_id = self.coletar_com_sourcify_em_503(cenario_com(envelope={"code": 2, "message": "sintetico", "result": {}}))
        self.assert_g5_sem_resposta(ficha_id, None)
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_goplus_sem_o_endereco_nao_barra(self):
        ficha_id = self.coletar_com_sourcify_em_503(cenario_com(envelope={"code": 1, "message": "OK", "result": {}}))
        self.assert_g5_sem_resposta(ficha_id, None)
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_goplus_com_is_open_source_0_grava_a_fonte_e_entra_no_livro(self):
        ficha_id = self.coletar_com_sourcify_em_503(cenario_com(aberto="0"))
        self.assert_g5_sem_resposta(ficha_id, 0)
        self.assertEqual(self.etapa(ficha_id, "G5")["nao_verificado"], [gate.NV_SOURCIFY])
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_a_referencia_diz_que_o_is_open_source_leva_a_fonte_do_goplus(self):
        valores = g3h_fechamento.linha_que_comeca_com(apoio.RAIZ_SKILL / "references" / "ficha.md", INICIO_VALORES_RASTREAVEIS)
        self.assertIn(TRECHO_G5_COM_A_FONTE_DO_GOPLUS, valores)
        for antigo in TRECHOS_G5_ANTIGOS:
            self.assertNotIn(antigo, valores)
        self.assertEqual(linguagem.ocorrencias_proibidas(valores), [])
        self.assertIn(("gate", "etapas", "G5", "brutos", "erro_http", "status"), validar_ficha.METADADOS_DE_FALHA_DO_GATE)


if __name__ == "__main__":
    unittest.main()
