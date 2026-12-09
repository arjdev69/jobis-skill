from __future__ import annotations

import json
import unittest
from typing import Any, Dict, List, Tuple

from apoio import CasoComDados
from test_correcao_gate import HOST_GOPLUS, goplus_em_sequencia, passo_goplus
from test_decisoes_gate_c import CasoGateC
from test_gate import Cenario

import gate
import http_util

URL_GOPLUS = "https://api.gopluslabs.io/api/v1/token_security/8453?contract_addresses=0x" + "ab" * 20
URL_DEXSCREENER = "https://api.dexscreener.com/tokens/v1/base/0x" + "ab" * 20


def envelope_goplus(code: Any) -> Dict[str, Any]:
    return {"code": code, "message": "resposta sintetica", "result": {}}


class ClienteComRespostasEmSequencia(http_util.Cliente):
    def __init__(self, respostas: List[Any]):
        super().__init__(offline=False, usar_cache=True, dormir=lambda _segundos: None, hosts_permitidos=http_util.HOSTS_DESCOBERTA)
        self._respostas = list(respostas)
        self.chamadas_de_rede = 0

    def _executar_rede(self, metodo: str, url: str, corpo: Any, timeout: float) -> Tuple[int, bytes]:
        self.chamadas_de_rede += 1
        return 200, json.dumps(self._respostas.pop(0)).encode("utf-8")


class TesteCacheDoDiaSemCodeTransitorioDoGoplus(CasoComDados):
    def consultar_tres_vezes(self, url: str, primeira: Any, seguinte: Any) -> Tuple[List[Any], ClienteComRespostasEmSequencia]:
        self.isolar_dados_em_pasta_exclusiva()
        cliente = ClienteComRespostasEmSequencia([primeira, seguinte])
        return [cliente.get_json(url) for _vez in range(3)], cliente

    def test_code_2_ou_5000_do_goplus_nao_fica_no_cache_do_dia(self):
        for code in (2, 5000, "2", 5000.0):
            with self.subTest(code=code):
                respostas, cliente = self.consultar_tres_vezes(URL_GOPLUS, envelope_goplus(code), envelope_goplus(1))
                self.assertEqual([resposta.de_cache for resposta in respostas], [False, False, True])
                self.assertEqual([resposta.dados["code"] for resposta in respostas], [code, 1, 1])
                self.assertEqual(cliente.chamadas_de_rede, 2)
                self.assertEqual(cliente.estatisticas()[HOST_GOPLUS]["cache"], 1)

    def test_code_1_e_codes_fora_da_g3e_continuam_no_cache_do_dia(self):
        for code in (1, 4011, 3):
            with self.subTest(code=code):
                respostas, cliente = self.consultar_tres_vezes(URL_GOPLUS, envelope_goplus(code), envelope_goplus(1))
                self.assertEqual([resposta.de_cache for resposta in respostas], [False, True, True])
                self.assertEqual([resposta.dados["code"] for resposta in respostas], [code, code, code])
                self.assertEqual(cliente.chamadas_de_rede, 1)

    def test_code_2_de_outro_provedor_continua_no_cache_do_dia(self):
        respostas, cliente = self.consultar_tres_vezes(URL_DEXSCREENER, envelope_goplus(2), envelope_goplus(1))
        self.assertEqual([resposta.de_cache for resposta in respostas], [False, True, True])
        self.assertEqual(cliente.chamadas_de_rede, 1)

    def test_codes_fora_do_cache_sao_os_codes_transitorios_do_gate(self):
        self.assertEqual(set(http_util.CODES_GOPLUS_FORA_DO_CACHE), set(gate.ORIGEM_POR_CODE_GOPLUS))


class TesteGateComCacheSemCodeTransitorioDoGoplus(CasoGateC):
    def consultas_ao_goplus(self, cliente: Any) -> Dict[str, int]:
        estatisticas = cliente.estatisticas().get(HOST_GOPLUS, {})
        return {"rede": estatisticas.get("chamadas", 0), "cache": estatisticas.get("cache", 0)}

    def test_code_1_da_nova_consulta_fica_no_cache_e_as_runs_seguintes_nao_gastam_orcamento(self):
        for code in (2, 5000):
            with self.subTest(code=code):
                self.isolar_dados_em_pasta_exclusiva()
                cenario = Cenario()
                cliente = self.cliente_de(goplus_em_sequencia(cenario, [passo_goplus(cenario, code), passo_goplus(cenario, 1)]))
                cliente.usar_cache = True
                orcamento = {"goplus": 25}
                primeira = self.rodar(cenario, cliente=cliente, orcamento=orcamento)
                self.assertEqual(primeira["nao_verificado"], [gate.NV_GOPLUS_CODIGO])
                segunda = self.rodar(cenario, cliente=cliente, orcamento=orcamento)
                self.assertEqual(segunda["veredito"], gate.VEREDITO_APROVADO, segunda["vetos"] + segunda["nao_verificado"])
                self.assertNotIn("code_do_cache_descartado", segunda["etapas"]["G3"]["brutos"])
                self.assertEqual(self.consultas_ao_goplus(cliente), {"rede": 2, "cache": 0})
                terceira = self.rodar(cenario, cliente=cliente, orcamento=orcamento)
                self.assertEqual(terceira["veredito"], gate.VEREDITO_APROVADO, terceira["vetos"] + terceira["nao_verificado"])
                self.assertEqual(terceira["chamadas"]["goplus"], 0)
                self.assertNotIn("code_do_cache_descartado", terceira["etapas"]["G3"]["brutos"])
                self.assertEqual(self.consultas_ao_goplus(cliente), {"rede": 2, "cache": 1})
                self.assertEqual(orcamento["goplus"], 23)


if __name__ == "__main__":
    unittest.main()
