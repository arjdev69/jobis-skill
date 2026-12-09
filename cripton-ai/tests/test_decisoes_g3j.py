from __future__ import annotations

import contextlib
import io
import os
import traceback
import unittest
import urllib.error
import urllib.parse
import urllib.request
import urllib.response
from datetime import date
from typing import Any, Callable, Dict, List, Optional, Tuple
from unittest import mock

import test_decisoes_integracao_f as integracao_f
from apoio import CasoComDados, resposta_fixture
from test_decisoes_gate_c import url_goplus, url_honeypot, url_sourcify
from test_decisoes_gate_f import (
    CHAMADAS_SEM_FALHA,
    DESTINO_FORA,
    HOST_FORA,
    URL_ORIGEM,
    URL_RPC,
    CasoGateF,
    SemRedeReal,
    cliente_com_rede_falsa,
    resposta_http,
)
from test_descobrir import BaseDescoberta, manifesto_ponta_a_ponta
from test_desfechos import CHAVE_A, BaseDesfechos
from test_gate import PROTOCOLO, Cenario

import cenarios
import comum
import descobrir
import desfechos
import fundamentos
import gate
import http_util
import linguagem
import mercado
import onchain
import protocolo as protocolo_descoberta
import reconfirmar
import snapshot
import universo

DETALHE_FIXO = "redirecionamento com destino inválido"
CODIGOS_SEGUIDOS_PELO_URLLIB_39 = (301, 302, 303, 307)
URLLIB_SEGUE_308 = hasattr(urllib.request.HTTPRedirectHandler, "http_error_308")
LOCATION_MALFORMADO = "https://[desvio.invalid/x"
LOCATIONS_MALFORMADOS = {
    "colchete sem fechar": LOCATION_MALFORMADO,
    "ipv6 sem fechar": "https://[::1",
    "colchete sem abrir": "https://desvio.invalid]/x",
    "sem esquema": "//[::1/desvio-sintetico",
    "fora do latin-1": "https://api.gopluslabs.io/desvio-sintetico-\u0100",
}
TRECHOS_DO_LOCATION = ("desvio", "::1", "\u0100", "IPv6", "Invalid", "latin-1")
DESTINO_PERMITIDO = "https://api.honeypot.is/v2/desvio-sintetico"
DESTINO_PERMITIDO_PARA_O_HONEYPOT = "https://sourcify.dev/desvio-sintetico"
URL_COINGECKO = "https://api.coingecko.com/api/v3/coins/x/market_chart"
ENDERECO_SINTETICO = "0x" + "ab" * 20
GOPLUS = "api.gopluslabs.io"


def estatistica(cliente: http_util.Cliente, url: str) -> Tuple[int, int]:
    registro = cliente.estatisticas()[urllib.parse.urlparse(url).hostname]
    return registro["chamadas"], registro["erros"]


def texto_completo(erro: BaseException) -> str:
    return "".join(traceback.format_exception(type(erro), erro, erro.__traceback__))


def detalhes_normalizados(valor: Any, detalhes: List[Any]) -> Any:
    if isinstance(valor, list):
        return [detalhes_normalizados(item, detalhes) for item in valor]
    if not isinstance(valor, dict):
        return valor
    copia = {chave: detalhes_normalizados(item, detalhes) for chave, item in valor.items()}
    if copia.get("tipo") == http_util.ErroHttp.__name__ and "detalhe" in copia:
        detalhes.append(copia["detalhe"])
        copia["detalhe"] = "<detalhe>"
    return copia


class RedeComCabecalhos(urllib.request.BaseHandler):
    handler_order = 50

    def __init__(self, roteiro: Dict[str, Any]):
        self.roteiro = dict(roteiro)
        self.pedidos: List[str] = []
        self.respostas: List[urllib.response.addinfourl] = []

    def https_open(self, pedido: urllib.request.Request) -> urllib.response.addinfourl:
        url = pedido.full_url
        self.pedidos.append(url)
        passo = self.roteiro[url]
        if isinstance(passo, BaseException):
            raise passo
        if callable(passo):
            return passo(pedido)
        codigo, cabecalhos = passo
        resposta = resposta_http(url, codigo, b"", dict(cabecalhos, **{"Content-Length": "0"}))
        self.respostas.append(resposta)
        return resposta

    def http_open(self, pedido: urllib.request.Request) -> urllib.response.addinfourl:
        raise AssertionError(f"pedido http fora do esperado: {pedido.full_url}")


def cliente_com_cabecalhos(roteiro: Dict[str, Any], hosts: Optional[frozenset] = None) -> Tuple[http_util.Cliente, RedeComCabecalhos]:
    cliente = http_util.Cliente(hosts_permitidos=hosts, usar_cache=False, guardar_bruto=False, dormir=lambda _segundos: None)
    rede = RedeComCabecalhos(roteiro)
    cliente._opener.add_handler(rede)
    return cliente, rede


class RedeQueRedireciona(urllib.request.BaseHandler):
    handler_order = 50

    def __init__(self, destino_para: Callable[[str], str]):
        self.destino_para = destino_para
        self.pedidos: List[str] = []

    def https_open(self, pedido: urllib.request.Request) -> urllib.response.addinfourl:
        self.pedidos.append(pedido.full_url)
        return resposta_http(pedido.full_url, 302, b"", {"Location": self.destino_para(pedido.full_url), "Content-Length": "0"})

    def http_open(self, pedido: urllib.request.Request) -> urllib.response.addinfourl:
        raise AssertionError(f"pedido http fora do esperado: {pedido.full_url}")


def cliente_que_redireciona(malformado: bool, hosts: Optional[frozenset] = None) -> Tuple[http_util.Cliente, RedeQueRedireciona]:
    cliente = http_util.Cliente(hosts_permitidos=hosts, usar_cache=False, guardar_bruto=False, dormir=lambda _segundos: None)

    def para_outro_host_permitido(url: str) -> str:
        host = urllib.parse.urlparse(url).hostname
        outros = sorted(cliente.hosts_permitidos - {host})
        if not outros:
            raise AssertionError(f"allowlist sem outro host para {host}")
        return f"https://{outros[0]}/desvio-sintetico"

    rede = RedeQueRedireciona((lambda _url: LOCATION_MALFORMADO) if malformado else para_outro_host_permitido)
    cliente._opener.add_handler(rede)
    return cliente, rede


class TesteG3jNoCliente(SemRedeReal, CasoComDados):
    def assert_erro_do_destino_invalido(self, erro: BaseException, codigo: int, url: str, location: str) -> None:
        self.assertIs(type(erro), http_util.ErroHttp)
        self.assertEqual((erro.status, erro.url, erro.detalhe), (codigo, url, DETALHE_FIXO))
        self.assertEqual(str(erro), f"HTTP {codigo} em {url} {DETALHE_FIXO}")
        completo = texto_completo(erro)
        self.assertNotIn(location, completo)
        for trecho in TRECHOS_DO_LOCATION:
            self.assertNotIn(trecho, completo)
        self.assertIsNone(erro.__cause__)
        self.assertIs(erro.__suppress_context__, True)

    def test_detalhe_fixo_sem_vocabulario_proibido(self):
        self.assertEqual(http_util.DETALHE_REDIRECIONAMENTO_COM_DESTINO_INVALIDO, DETALHE_FIXO)
        self.assertEqual(linguagem.ocorrencias_proibidas(DETALHE_FIXO), [])

    def test_location_malformado_vira_erro_http_do_redirecionamento_no_get(self):
        for codigo in CODIGOS_SEGUIDOS_PELO_URLLIB_39:
            for nome, location in LOCATIONS_MALFORMADOS.items():
                with self.subTest(codigo=codigo, forma=nome):
                    cliente, rede = cliente_com_rede_falsa([], {URL_ORIGEM: (codigo, location)})
                    with self.assertRaises(http_util.ErroHttp) as contexto:
                        cliente.get_json(URL_ORIGEM)
                    self.assert_erro_do_destino_invalido(contexto.exception, codigo, URL_ORIGEM, location)
                    self.assertEqual(rede.pedidos, [URL_ORIGEM])
                    self.assertEqual(rede.inesperados, [])
                    self.assertEqual(estatistica(cliente, URL_ORIGEM), (1, 1))

    def test_location_malformado_vira_erro_http_do_redirecionamento_no_post_de_rpc(self):
        corpo = onchain.corpo_rpc("eth_blockNumber", [])
        for codigo in CODIGOS_SEGUIDOS_PELO_URLLIB_39:
            with self.subTest(codigo=codigo):
                cliente, rede = cliente_com_rede_falsa([], {URL_RPC: (codigo, LOCATION_MALFORMADO)})
                with self.assertRaises(http_util.ErroHttp) as contexto:
                    cliente.post_json(URL_RPC, corpo)
                self.assert_erro_do_destino_invalido(contexto.exception, codigo, URL_RPC, LOCATION_MALFORMADO)
                self.assertEqual(rede.pedidos, [URL_RPC])
                self.assertEqual(estatistica(cliente, URL_RPC), (1, 1))

    def test_cabecalho_uri_malformado_tem_o_mesmo_tratamento(self):
        cliente, rede = cliente_com_cabecalhos({URL_ORIGEM: (302, {"URI": "https://[::1"})})
        with self.assertRaises(http_util.ErroHttp) as contexto:
            cliente.get_json(URL_ORIGEM)
        self.assert_erro_do_destino_invalido(contexto.exception, 302, URL_ORIGEM, "https://[::1")
        self.assertEqual(rede.pedidos, [URL_ORIGEM])
        self.assertEqual(estatistica(cliente, URL_ORIGEM), (1, 1))

    def test_resposta_do_redirecionamento_e_fechada(self):
        cliente, rede = cliente_com_cabecalhos({URL_ORIGEM: (307, {"Location": LOCATION_MALFORMADO})})
        with self.assertRaises(http_util.ErroHttp):
            cliente.get_json(URL_ORIGEM)
        self.assertEqual(len(rede.respostas), 1)
        self.assertTrue(rede.respostas[0].fp.closed)

    def test_na_cadeia_guarda_a_url_pedida_e_o_status_do_salto_malformado(self):
        intermediaria = URL_ORIGEM + "&passo=2"
        for primeiro in CODIGOS_SEGUIDOS_PELO_URLLIB_39:
            for segundo in CODIGOS_SEGUIDOS_PELO_URLLIB_39:
                with self.subTest(primeiro=primeiro, segundo=segundo):
                    cliente, rede = cliente_com_rede_falsa([], {URL_ORIGEM: (primeiro, intermediaria), intermediaria: (segundo, LOCATION_MALFORMADO)})
                    with self.assertRaises(http_util.ErroHttp) as contexto:
                        cliente.get_json(URL_ORIGEM)
                    self.assert_erro_do_destino_invalido(contexto.exception, segundo, URL_ORIGEM, LOCATION_MALFORMADO)
                    self.assertNotIn("passo", texto_completo(contexto.exception))
                    self.assertEqual(rede.pedidos, [URL_ORIGEM, intermediaria])
                    self.assertEqual(estatistica(cliente, URL_ORIGEM), (1, 1))
        intermediaria_rpc = urllib.parse.urljoin(URL_RPC, "/?passo=2")
        cliente, rede = cliente_com_rede_falsa([], {URL_RPC: (302, intermediaria_rpc), intermediaria_rpc: (303, LOCATION_MALFORMADO)})
        with self.assertRaises(http_util.ErroHttp) as contexto:
            cliente.post_json(URL_RPC, onchain.corpo_rpc("eth_blockNumber", []))
        self.assert_erro_do_destino_invalido(contexto.exception, 303, URL_RPC, LOCATION_MALFORMADO)
        self.assertEqual(rede.pedidos, [URL_RPC, intermediaria_rpc])
        self.assertEqual(estatistica(cliente, URL_RPC), (1, 1))

    @unittest.skipIf(URLLIB_SEGUE_308, "o urllib desta versão segue o 308")
    def test_308_malformado_continua_erro_http_308_quando_o_urllib_nao_segue_308(self):
        for metodo, url in (("GET", URL_ORIGEM), ("POST", URL_RPC)):
            with self.subTest(metodo=metodo):
                cliente, rede = cliente_com_rede_falsa([], {url: (308, LOCATION_MALFORMADO)})
                with self.assertRaises(http_util.ErroHttp) as contexto:
                    if metodo == "GET":
                        cliente.get_json(url)
                    else:
                        cliente.post_json(url, onchain.corpo_rpc("eth_blockNumber", []))
                erro = contexto.exception
                self.assertIs(type(erro), http_util.ErroHttp)
                self.assertEqual((erro.status, erro.url, erro.detalhe), (308, url, ""))
                self.assertEqual(rede.pedidos, [url])
                self.assertEqual(estatistica(cliente, url), (1, 1))

    @unittest.skipUnless(URLLIB_SEGUE_308, "o urllib desta versão não segue o 308")
    def test_308_malformado_vira_erro_http_do_redirecionamento_quando_o_urllib_segue_308(self):
        for metodo, url in (("GET", URL_ORIGEM), ("POST", URL_RPC)):
            with self.subTest(metodo=metodo):
                cliente, rede = cliente_com_rede_falsa([], {url: (308, LOCATION_MALFORMADO)})
                with self.assertRaises(http_util.ErroHttp) as contexto:
                    if metodo == "GET":
                        cliente.get_json(url)
                    else:
                        cliente.post_json(url, onchain.corpo_rpc("eth_blockNumber", []))
                self.assert_erro_do_destino_invalido(contexto.exception, 308, url, LOCATION_MALFORMADO)
                self.assertEqual(rede.pedidos, [url])
                self.assertEqual(estatistica(cliente, url), (1, 1))
        intermediaria = URL_ORIGEM + "&passo=2"
        cliente, rede = cliente_com_rede_falsa([], {URL_ORIGEM: (308, intermediaria), intermediaria: (308, LOCATION_MALFORMADO)})
        with self.assertRaises(http_util.ErroHttp) as contexto:
            cliente.get_json(URL_ORIGEM)
        self.assert_erro_do_destino_invalido(contexto.exception, 308, URL_ORIGEM, LOCATION_MALFORMADO)
        self.assertEqual(rede.pedidos, [URL_ORIGEM, intermediaria])

    def test_url_invalida_do_chamador_continua_value_error(self):
        for url in ("https://[::1", "https://[desvio.invalid/x"):
            with self.subTest(url=url):
                cliente, rede = cliente_com_rede_falsa([])
                with self.assertRaises(ValueError) as contexto:
                    cliente.get_json(url)
                self.assertNotIsInstance(contexto.exception, http_util.ErroHttp)
                self.assertEqual(rede.pedidos, [])
                self.assertEqual(cliente.estatisticas(), {})

    def test_value_error_do_opener_fora_do_redirecionamento_continua_como_hoje(self):
        sintetico = ValueError("falha sintética do opener")
        cliente, rede = cliente_com_cabecalhos({URL_ORIGEM: sintetico})
        with self.assertRaises(ValueError) as contexto:
            cliente.get_json(URL_ORIGEM)
        self.assertIs(contexto.exception, sintetico)
        self.assertEqual(rede.pedidos, [URL_ORIGEM])
        self.assertEqual(cliente.estatisticas(), {})

    def test_value_error_do_opener_no_salto_seguinte_continua_como_hoje(self):
        intermediaria = URL_ORIGEM + "&passo=2"
        for codigo in CODIGOS_SEGUIDOS_PELO_URLLIB_39:
            with self.subTest(codigo=codigo):
                sintetico = ValueError("falha sintética do opener no salto seguinte")
                cliente, rede = cliente_com_cabecalhos({URL_ORIGEM: (codigo, {"Location": intermediaria}), intermediaria: sintetico})
                with self.assertRaises(ValueError) as contexto:
                    cliente.get_json(URL_ORIGEM)
                self.assertIs(contexto.exception, sintetico)
                self.assertEqual(rede.pedidos, [URL_ORIGEM, intermediaria])
                self.assertEqual(cliente.estatisticas(), {})

    def test_nova_tentativa_do_mesmo_pedido_depois_de_salto_seguido_ainda_converte_o_malformado(self):
        intermediaria = URL_ORIGEM + "&passo=2"
        locations = [intermediaria, LOCATION_MALFORMADO]

        def origem(pedido: urllib.request.Request) -> urllib.response.addinfourl:
            return resposta_http(pedido.full_url, 302, b"", {"Location": locations.pop(0), "Content-Length": "0"})

        cliente, rede = cliente_com_cabecalhos({URL_ORIGEM: origem, intermediaria: urllib.error.URLError("falha sintética de rede")})
        with self.assertRaises(http_util.ErroHttp) as contexto:
            cliente.get_json(URL_ORIGEM)
        self.assert_erro_do_destino_invalido(contexto.exception, 302, URL_ORIGEM, LOCATION_MALFORMADO)
        self.assertEqual(rede.pedidos, [URL_ORIGEM, intermediaria, URL_ORIGEM])
        self.assertEqual(estatistica(cliente, URL_ORIGEM), (1, 1))

    def test_casos_da_g3h_nao_mudam(self):
        cliente, rede = cliente_com_rede_falsa([], {URL_ORIGEM: (302, DESTINO_FORA)})
        with self.assertRaises(http_util.RedirecionamentoForaDaAllowlist) as contexto:
            cliente.get_json(URL_ORIGEM)
        self.assertEqual((contexto.exception.status, contexto.exception.url, contexto.exception.host_destino), (302, URL_ORIGEM, HOST_FORA))
        self.assertEqual(rede.pedidos, [URL_ORIGEM])
        for nome, destino in {"outro host permitido": DESTINO_PERMITIDO, "esquema recusado no mesmo host": "gopher://api.gopluslabs.io/x", "sem Location": None}.items():
            with self.subTest(nome):
                if destino is None:
                    cliente, rede = cliente_com_rede_falsa([], status_por_url={URL_ORIGEM: 302})
                else:
                    cliente, rede = cliente_com_rede_falsa([], {URL_ORIGEM: (302, destino)})
                with self.assertRaises(http_util.ErroHttp) as contexto:
                    cliente.get_json(URL_ORIGEM)
                self.assertIs(type(contexto.exception), http_util.ErroHttp)
                self.assertEqual(contexto.exception.status, 302)
                self.assertNotEqual(contexto.exception.detalhe, DETALHE_FIXO)
                self.assertEqual(rede.pedidos, [URL_ORIGEM])
                self.assertEqual(estatistica(cliente, URL_ORIGEM), (1, 1))
        destino = "https://api.gopluslabs.io/api/v1/token_security/1?contract_addresses=0x" + "cd" * 20
        dados = {"code": 1, "message": "OK", "result": {}}
        cliente, rede = cliente_com_rede_falsa([resposta_fixture(destino, dados)], {URL_ORIGEM: (302, destino)})
        self.assertEqual(cliente.get_json(URL_ORIGEM).dados, dados)
        self.assertEqual(rede.pedidos, [URL_ORIGEM, destino])


class TesteG3jNoGate(CasoGateF):
    def comparar(self, cenario: Cenario, url: str, destino_permitido: str, codigo: int = 302, modo: str = gate.MODO_DESCOBRIR) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, int], Dict[str, int]]:
        orcamento_malformado = {"goplus": 25}
        malformado = self.rodar_na_rede_falsa(cenario, {url: (codigo, LOCATION_MALFORMADO)}, modo=modo, orcamento=orcamento_malformado)
        orcamento_permitido = {"goplus": 25}
        permitido = self.rodar_na_rede_falsa(cenario, {url: (codigo, destino_permitido)}, modo=modo, orcamento=orcamento_permitido)
        detalhes_malformado: List[Any] = []
        detalhes_permitido: List[Any] = []
        self.assertEqual(detalhes_normalizados(malformado, detalhes_malformado), detalhes_normalizados(permitido, detalhes_permitido))
        self.assertTrue(detalhes_malformado)
        self.assertEqual(set(detalhes_malformado), {DETALHE_FIXO})
        self.assertNotIn(DETALHE_FIXO, detalhes_permitido)
        self.assertEqual(orcamento_malformado, orcamento_permitido)
        for trecho in TRECHOS_DO_LOCATION:
            self.assertNotIn(trecho, repr(malformado))
        return malformado, permitido, orcamento_malformado, orcamento_permitido

    def test_goplus_com_location_malformado_vira_nv_erro_rede_como_o_302_para_host_permitido(self):
        for modo in gate.MODOS:
            for codigo in CODIGOS_SEGUIDOS_PELO_URLLIB_39:
                with self.subTest(modo=modo, codigo=codigo):
                    cenario = Cenario()
                    resultado, _permitido, orcamento, _ = self.comparar(cenario, url_goplus(cenario), DESTINO_PERMITIDO, codigo, modo)
                    self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO)
                    self.assertEqual(resultado["nao_verificado"], [gate.NV_ERRO_REDE])
                    g3 = resultado["etapas"]["G3"]
                    self.assertEqual(g3["nao_verificado"], [gate.NV_ERRO_REDE])
                    self.assertNotIn("erro_interno", g3["brutos"])
                    self.assertEqual(g3["brutos"]["erro_http"], {"tipo": "ErroHttp", "status": codigo, "detalhe": DETALHE_FIXO})
                    self.assertEqual(g3["brutos"]["orcamento_goplus_antes"], 25)
                    self.assertEqual(orcamento["goplus"], 24)
                    self.assertEqual(resultado["chamadas"], CHAMADAS_SEM_FALHA)
                    self.assertIs(descobrir.nv_reavaliavel(resultado), True)
                    self.assertIs(descobrir.tem_falha_de_rede(resultado), True)

    def test_honeypot_sourcify_e_rpcs_com_location_malformado_seguem_o_302_para_host_permitido(self):
        cenario = Cenario()
        g4, _, _, _ = self.comparar(cenario, url_honeypot(cenario), DESTINO_PERMITIDO_PARA_O_HONEYPOT)
        self.assertEqual(g4["etapas"]["G4"]["brutos"]["erro_http"], {"tipo": "ErroHttp", "status": 302, "detalhe": DETALHE_FIXO})
        self.assertEqual(g4["chamadas"], CHAMADAS_SEM_FALHA)
        g5, _, _, _ = self.comparar(cenario, url_sourcify(cenario), DESTINO_PERMITIDO)
        self.assertEqual(g5["etapas"]["G5"]["brutos"]["erro_http"], {"tipo": "ErroHttp", "status": 302, "detalhe": DETALHE_FIXO})
        for nome_rede in ("ethereum", "bsc"):
            with self.subTest(rede=nome_rede):
                cenario = Cenario(rede=nome_rede)
                rpcs = comum.REDES[nome_rede]["rpcs"]
                orcamento_malformado = {"goplus": 25}
                malformado = self.rodar_na_rede_falsa(cenario, {url: (302, LOCATION_MALFORMADO) for url in rpcs}, orcamento=orcamento_malformado)
                permitido = self.rodar_na_rede_falsa(cenario, {url: (302, DESTINO_PERMITIDO) for url in rpcs})
                detalhes: List[Any] = []
                self.assertEqual(detalhes_normalizados(malformado, detalhes), detalhes_normalizados(permitido, []))
                self.assertEqual(set(detalhes), {DETALHE_FIXO})
                g0 = malformado["etapas"]["G0"]
                self.assertEqual(g0["nao_verificado"], [gate.NV_ERRO_REDE])
                self.assertEqual([falha["erro"] for falha in g0["brutos"]["erro_rpc"]], ["ErroHttp"] * len(rpcs))
                self.assertEqual(malformado["chamadas"]["rpc"], len(rpcs))
                self.assertIs(descobrir.nv_reavaliavel(malformado), True)


class TesteG3jNoEstagioGateDoDescobrir(SemRedeReal, BaseDescoberta):
    rodar_tudo = integracao_f.TesteG3hDoClienteRealAoEstagioGate.rodar_tudo
    fila_por_rede = integracao_f.TesteG3hDoClienteRealAoEstagioGate.fila_por_rede
    url_goplus_do_token = integracao_f.TesteG3hDoClienteRealAoEstagioGate.url_goplus_do_token

    def setUp(self) -> None:
        super().setUp()
        self.respostas = manifesto_ponta_a_ponta(protocolo_descoberta.carregar()[0])

    def test_goplus_com_location_malformado_e_reavaliado_como_o_302_para_host_permitido(self):
        _saida, controle, _criados, _rede = self.rodar_tudo()
        chave = self.fila_por_rede(controle)["base"]
        url = self.url_goplus_do_token(chave)
        rodadas = {}
        for nome, destino in (("malformado", LOCATION_MALFORMADO), ("permitido", DESTINO_PERMITIDO)):
            saida, gate_ck, criados, rede = self.rodar_tudo({url: (302, destino)})
            saida = saida.replace(self.ultima_run(), "<run_id>").replace(os.environ["CRIPTON_DATA"], "<dados>")
            rodadas[nome] = (saida, gate_ck, criados[0].estatisticas(), rede.pedidos.count(url))
        saida, gate_ck, estatisticas, pedidos = rodadas["malformado"]
        resultado = gate_ck["resultados"][chave]
        self.assertEqual(resultado["nao_verificado"], [gate.NV_ERRO_REDE])
        self.assertEqual(resultado["tentativa_anterior"]["nao_verificado"], [gate.NV_ERRO_REDE])
        self.assertEqual(resultado["etapas"]["G3"]["brutos"]["erro_http"], {"tipo": "ErroHttp", "status": 302, "detalhe": DETALHE_FIXO})
        self.assertEqual(gate_ck["reavaliados"], [chave])
        self.assertEqual(pedidos, 2)
        self.assertEqual(gate_ck["orcamento_restante"]["goplus"], controle["orcamento_restante"]["goplus"] - 1)
        self.assertEqual((estatisticas[GOPLUS]["chamadas"], estatisticas[GOPLUS]["erros"]), (len(gate_ck["fila"]) + 1, 2))
        saida_permitido, gate_permitido, estatisticas_permitido, pedidos_permitido = rodadas["permitido"]
        self.assertEqual(saida, saida_permitido)
        self.assertEqual(estatisticas, estatisticas_permitido)
        self.assertEqual(pedidos, pedidos_permitido)
        for campo in ("fila", "reavaliados", "recuperados", "nao_reavaliados", "orcamento_restante"):
            self.assertEqual(gate_ck[campo], gate_permitido[campo], campo)
        detalhes: List[Any] = []
        self.assertEqual(detalhes_normalizados(gate_ck["resultados"], detalhes), detalhes_normalizados(gate_permitido["resultados"], []))
        self.assertEqual(set(detalhes), {DETALHE_FIXO})


class TesteG3jForaDoGate(SemRedeReal, BaseDescoberta):
    def comparar(self, executar: Callable[[http_util.Cliente], Any], hosts: Optional[frozenset] = None) -> Tuple[Any, Any]:
        resultados = []
        for malformado in (False, True):
            cliente, rede = cliente_que_redireciona(malformado, hosts)
            obtido = executar(cliente)
            self.assertTrue(rede.pedidos)
            self.assertFalse(any("desvio" in pedido for pedido in rede.pedidos), rede.pedidos)
            estatisticas = cliente.estatisticas()
            self.assertTrue(estatisticas)
            self.assertEqual({host: registro["chamadas"] for host, registro in estatisticas.items()}, {host: registro["erros"] for host, registro in estatisticas.items()})
            resultados.append((obtido, estatisticas))
        return resultados[0], resultados[1]

    def test_excecao_e_descrita_pelo_descobrir_como_o_302_para_host_permitido(self):
        def capturar(cliente: http_util.Cliente) -> Any:
            with self.assertRaises(http_util.ErroHttp) as contexto:
                cliente.get_json(URL_COINGECKO)
            erro = contexto.exception
            return (type(erro), erro.status, erro.url, descobrir.descrever_erro_http(erro), descobrir.dados_do_erro_http(erro))

        permitido, malformado = self.comparar(capturar)
        self.assertEqual(permitido, malformado)
        self.assertEqual(malformado[0][:4], (http_util.ErroHttp, 302, URL_COINGECKO, "HTTP 302 em api.coingecko.com"))

    def test_descobrir_coletar_termina_em_execucao_parcial_sem_traceback(self):
        def coletar(cliente: http_util.Cliente) -> Tuple[int, str, Any, Any]:
            self.trocar_pasta_dados()
            saida = io.StringIO()
            with contextlib.redirect_stdout(saida):
                codigo = descobrir.main(["coletar", "--offline", "--fixtures", str(self.fixtures_vazias)], fabrica_cliente=lambda: cliente)
            run_id = self.ultima_run()
            estado = descobrir.ler_estado(run_id)
            return codigo, saida.getvalue().replace(run_id, "<run_id>"), estado.get("status"), estado["estagios"]["coletar"].get("estado")

        permitido, malformado = self.comparar(coletar, http_util.HOSTS_DESCOBERTA)
        self.assertEqual(permitido, malformado)
        self.assertEqual(malformado[0][0], descobrir.CODIGO_PARCIAL)
        self.assertEqual(malformado[0][3], "parcial")
        self.assertIn("HTTP 302 em api.coingecko.com", malformado[0][1])

    def test_universo_e_fundamentos_seguem_o_ramo_de_erro_http(self):
        def token_pairs(cliente: http_util.Cliente) -> Tuple[bool, List[Dict[str, Any]]]:
            erros: List[Dict[str, Any]] = []
            ok = universo._baixar_token_pairs(cliente, "ethereum", ENDERECO_SINTETICO, {}, {}, erros, [])
            return ok, erros

        def tokens(cliente: http_util.Cliente) -> Tuple[set, List[Dict[str, Any]]]:
            falhas: set = set()
            erros: List[Dict[str, Any]] = []
            universo._baixar_tokens(cliente, {"ethereum": [ENDERECO_SINTETICO]}, 30, {}, {}, falhas, erros, [])
            return falhas, erros

        for nome, executar in (("token-pairs", token_pairs), ("tokens", tokens)):
            with self.subTest(nome):
                permitido, malformado = self.comparar(executar, http_util.HOSTS_DESCOBERTA)
                self.assertEqual(permitido, malformado)
                self.assertEqual([(erro["erro"], erro["status"]) for erro in malformado[0][1]], [("ErroHttp", 302)])

        def baixar(cliente: http_util.Cliente) -> Tuple[int, str]:
            erro = io.StringIO()
            with mock.patch.object(fundamentos.Cliente, "do_ambiente", return_value=cliente), contextlib.redirect_stderr(erro), contextlib.redirect_stdout(io.StringIO()):
                codigo = fundamentos.main(["baixar"])
            return codigo, erro.getvalue()

        permitido, malformado = self.comparar(baixar, http_util.HOSTS_DESCOBERTA)
        self.assertEqual(permitido, malformado)
        self.assertEqual(malformado[0], (3, "DefiLlama indisponivel (ErroHttp); rode de novo mais tarde\n"))

    def test_reconfirmar_mercado_cenarios_snapshot_e_onchain_seguem_o_ramo_de_erro_http(self):
        membro = {"asset_key": "arbitrum:" + ENDERECO_SINTETICO, "definicao_pares": reconfirmar.DEFINICAO_TODOS_OS_PARES}
        permitido, malformado = self.comparar(lambda cliente: reconfirmar.reconfirmar(cliente, [membro], PROTOCOLO)[0])
        self.assertEqual(permitido, malformado)
        self.assertEqual(malformado[0]["motivo"], "erro HTTP 302")

        permitido, malformado = self.comparar(lambda cliente: mercado.promocao_paga(cliente, "ethereum", ENDERECO_SINTETICO))
        self.assertEqual(permitido, malformado)
        self.assertEqual(malformado[0]["motivo"], "ordens pagas indisponíveis: ErroHttp")

        def consultar(cliente: http_util.Cliente) -> Tuple[int, Any]:
            with mock.patch.object(http_util.Cliente, "do_ambiente", return_value=cliente), contextlib.redirect_stdout(io.StringIO()):
                codigo = cenarios.main(["cambio", "--data", "2026-12-01"])
            return codigo, cenarios.cambio(cliente, "2026-12-01")["usd_brl"]["motivo"]

        (permitido, _), (malformado, _) = self.comparar(consultar)
        self.assertEqual(permitido, malformado)
        self.assertEqual(malformado, (cenarios.CODIGO_FALHA, "câmbio indisponível: ErroHttp"))

        self.assertEqual(self.comparar(snapshot._simbolos_top)[1][0], None)
        permitido, malformado = self.comparar(lambda cliente: snapshot._candidatos_por_endereco(cliente, ENDERECO_SINTETICO))
        self.assertEqual(permitido, malformado)
        self.assertEqual({falha["erro"] for falha in malformado[0][1]}, {"ErroHttp"})

        def falhas_onchain(cliente: http_util.Cliente) -> List[Tuple[str, str]]:
            with self.assertRaises(onchain.ErroOnchain) as contexto:
                onchain.chamar(cliente, "ethereum", "eth_blockNumber", [])
            return [(falha["tipo"], falha["erro"]) for falha in contexto.exception.falhas]

        permitido, malformado = self.comparar(falhas_onchain)
        self.assertEqual(permitido, malformado)
        self.assertEqual(malformado[0], [("rede", "ErroHttp")] * len(comum.REDES["ethereum"]["rpcs"]))

    def test_coletor_de_desfechos_adia(self):
        def adiou(cliente: http_util.Cliente) -> bool:
            with self.assertRaises(desfechos._Adiar):
                desfechos._Coletor(cliente, date(2026, 12, 7))._chamar(URL_COINGECKO, (200,), True)
            return True

        permitido, malformado = self.comparar(adiou, desfechos.HOSTS_DESFECHOS)
        self.assertEqual(permitido, malformado)


class TesteG3jDesfechosAdia(SemRedeReal, BaseDesfechos):
    def coletar(self, malformado: bool) -> Tuple[int, str, str, Dict[str, Any]]:
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        cliente, rede = cliente_que_redireciona(malformado, desfechos.HOSTS_DESFECHOS)
        saida = io.StringIO()
        erro = io.StringIO()
        with mock.patch.object(desfechos, "_criar_cliente", return_value=cliente), contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro):
            codigo = desfechos.main(["coletar"])
        self.assertTrue(rede.pedidos)
        return codigo, saida.getvalue(), erro.getvalue(), cliente.estatisticas()

    def test_desfechos_coletar_adia_com_codigo_3(self):
        malformado = self.coletar(True)
        self.assertEqual(malformado[0], 3, malformado)
        self.assertIn(desfechos.MENSAGEM_PARCIAL, malformado[1])
        self.assertEqual(malformado[2], "")
        self.assertNotIn("IPv6", malformado[1] + malformado[2])
        self.assertEqual(self.linhas_desfechos(), [])
        self.trocar_pasta_dados()
        self.assertEqual(self.coletar(False), malformado)

    def trocar_pasta_dados(self) -> None:
        self.isolar_dados_em_pasta_exclusiva()
