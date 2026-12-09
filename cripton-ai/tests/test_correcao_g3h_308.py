from __future__ import annotations

import unittest
import urllib.request

from apoio import CasoComDados, resposta_fixture
from test_decisoes_gate_f import DESTINO_FORA, HOST_FORA, URL_ORIGEM, SemRedeReal, cliente_com_rede_falsa

import http_util

DESTINO_NO_MESMO_HOST = "https://api.gopluslabs.io/api/v1/token_security/1?contract_addresses=0x" + "cd" * 20
DADOS = {"code": 1, "message": "OK", "result": {}}
URLLIB_SEGUE_308 = hasattr(urllib.request.HTTPRedirectHandler, "http_error_308")


class TesteG3hRedirecionamento308(SemRedeReal, CasoComDados):
    def test_308_para_fora_da_allowlist_e_falha_de_allowlist_em_qualquer_versao(self):
        cliente, rede = cliente_com_rede_falsa([], {URL_ORIGEM: (308, DESTINO_FORA)})
        with self.assertRaises(http_util.RedirecionamentoForaDaAllowlist) as contexto:
            cliente.get_json(URL_ORIGEM)
        self.assertEqual((contexto.exception.status, contexto.exception.host_destino), (308, HOST_FORA))
        self.assertEqual(rede.pedidos, [URL_ORIGEM])

    @unittest.skipIf(URLLIB_SEGUE_308, "o urllib desta versão segue o 308")
    def test_308_no_mesmo_host_continua_erro_http_quando_o_urllib_nao_segue_308(self):
        cliente, rede = cliente_com_rede_falsa([resposta_fixture(DESTINO_NO_MESMO_HOST, DADOS)], {URL_ORIGEM: (308, DESTINO_NO_MESMO_HOST)})
        with self.assertRaises(http_util.ErroHttp) as contexto:
            cliente.get_json(URL_ORIGEM)
        self.assertIs(type(contexto.exception), http_util.ErroHttp)
        self.assertEqual(contexto.exception.status, 308)
        self.assertEqual(rede.pedidos, [URL_ORIGEM])

    @unittest.skipUnless(URLLIB_SEGUE_308, "o urllib desta versão não segue o 308")
    def test_308_no_mesmo_host_continua_seguido_quando_o_urllib_segue_308(self):
        cliente, rede = cliente_com_rede_falsa([resposta_fixture(DESTINO_NO_MESMO_HOST, DADOS)], {URL_ORIGEM: (308, DESTINO_NO_MESMO_HOST)})
        resposta = cliente.get_json(URL_ORIGEM)
        self.assertEqual(resposta.dados, DADOS)
        self.assertEqual(rede.pedidos, [URL_ORIGEM, DESTINO_NO_MESMO_HOST])
