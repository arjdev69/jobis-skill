from __future__ import annotations

import json
import unittest
import urllib.parse
from typing import Any, Callable, Dict, List, Optional, Tuple

from test_decisoes_reavaliacao import APROVADO, BaseReavaliacao, CenarioReavaliacao, falha
from test_descobrir import sinal_rank_correto, tokens_padrao, url_token_pairs

import comum
import descobrir
import gate
import linguagem
import universo
import verificar_funil

APROVADO_COM_CHAVE = dict(APROVADO, nv_transitorios={})
CORPO_RPC = {"jsonrpc": "2.0", "id": 1, "method": "eth_chainId", "params": []}
GOPLUS = "api.gopluslabs.io"
DEXSCREENER = "api.dexscreener.com"
RPC_ETHEREUM = "https://ethereum-rpc.publicnode.com"
RPC_ARBITRUM = "https://arb1.arbitrum.io/rpc"
SOURCIFY_POR_REDE = {"NV_SOURCIFY": "sourcify_sem_resposta_por_rede"}
SOURCIFY_POR_GOPLUS = {"NV_SOURCIFY": "goplus_sem_resposta"}
CAMPOS_NULOS_POR_HONEYPOT = {"NV_GOPLUS_CAMPOS_NULOS": "honeypot_sem_resposta_por_rede"}
GOPLUS_CODE_2 = {"NV_GOPLUS_CODIGO": "goplus_code_2"}
GOPLUS_CODE_5000 = {"NV_GOPLUS_CODIGO": "goplus_code_5000"}


def transitoria(transitorios: Dict[str, str], *outros: str) -> Dict[str, Any]:
    return {"veredito": "NAO_VERIFICADO", "vetos": [], "nao_verificado": list(transitorios) + list(outros), "nv_transitorios": dict(transitorios)}


def com_transitorios(resultado: Dict[str, Any], transitorios: Any) -> Dict[str, Any]:
    return dict(resultado, nv_transitorios=transitorios)


def url_goplus(rede: str, endereco: str) -> str:
    return f"https://api.gopluslabs.io/api/v1/token_security/{comum.REDES[rede]['goplus']}?contract_addresses={endereco}"


def limites_seguidos(url: str, metodo: str = "GET", corpo: Any = None) -> Dict[str, Any]:
    return {"metodo": metodo, "url": url, "corpo": corpo, "sequencia": [{"status": 429, "dados": {}}, {"status": 429, "dados": {}}]}


def hostname(url: str) -> str:
    return urllib.parse.urlparse(url).hostname


class CenarioComParada(CenarioReavaliacao):
    def __init__(
        self,
        roteiro_gate: Dict[int, List[Any]],
        paradas_no_gate: Optional[Dict[int, Tuple[str, str]]] = None,
        parada_no_token_pairs: Optional[int] = None,
    ):
        super().__init__(roteiro_gate)
        self.paradas_no_gate = {self.chave(indice): passo for indice, passo in (paradas_no_gate or {}).items()}
        self.parada_no_token_pairs = self.chave(parada_no_token_pairs) if parada_no_token_pairs is not None else None
        self.gate_extra = self._parar_host_na_primeira_chamada

    def _parar_host_na_primeira_chamada(self, cliente, contexto, _orcamento) -> None:
        chave = contexto["asset_key"]
        if chave not in self.paradas_no_gate or self.chamadas["gate:" + chave] != 1:
            return
        metodo, url = self.paradas_no_gate[chave]
        if metodo == "POST":
            cliente.post_json(url, CORPO_RPC)
        else:
            cliente.get_json(url, cache=False)

    def pares_completos(self, cliente, rede, endereco, protocolo, cache=True) -> Dict[str, Any]:
        chave = comum.asset_key(rede, endereco)
        if chave == self.parada_no_token_pairs and self.chamadas["pares:" + chave] == 0:
            self.chamadas["pares:" + chave] += 1
            cliente.get_json(url_token_pairs(rede, endereco), cache=False)
        return super().pares_completos(cliente, rede, endereco, protocolo, cache=cache)


class TestePredicadoReavaliavel(unittest.TestCase):
    def test_nv_marcado_como_transitorio_pelo_gate_e_reavaliavel(self):
        casos = [
            transitoria(SOURCIFY_POR_REDE),
            transitoria(SOURCIFY_POR_GOPLUS, "NV_ERRO_REDE"),
            transitoria(dict(SOURCIFY_POR_GOPLUS, **GOPLUS_CODE_2)),
            transitoria(CAMPOS_NULOS_POR_HONEYPOT, "NV_ERRO_REDE"),
            transitoria(CAMPOS_NULOS_POR_HONEYPOT, "NV_HOST_PARADO"),
            transitoria(GOPLUS_CODE_2),
            transitoria(GOPLUS_CODE_5000),
        ]
        for resultado in casos:
            with self.subTest(resultado=resultado):
                self.assertIs(descobrir.nv_reavaliavel(resultado), True)
                self.assertIs(descobrir.tem_falha_de_rede(resultado), True)
                self.assertIs(descobrir.reavaliacao_recuperou(resultado), False)

    def test_nv_misto_com_codigo_que_nao_e_transitorio_nao_e_reavaliavel(self):
        casos = [
            transitoria(SOURCIFY_POR_REDE, "NV_HONEYPOT_HEURISTICA"),
            transitoria(GOPLUS_CODE_2, "NV_IDENTIDADE"),
            transitoria(CAMPOS_NULOS_POR_HONEYPOT, "NV_ERRO_REDE", "NV_SOURCIFY"),
            dict(transitoria(SOURCIFY_POR_REDE), veredito="VETO", vetos=["G_HONEYPOT_SIMULADO"]),
            dict(transitoria(GOPLUS_CODE_2), vetos=["G_LP_DESTRAVADO"]),
            dict(transitoria(GOPLUS_CODE_2), veredito="APROVADO"),
        ]
        for resultado in casos:
            with self.subTest(resultado=resultado):
                self.assertIs(descobrir.nv_reavaliavel(resultado), False)

    def test_transitorios_de_tipo_errado_ou_de_codigo_ausente_nao_ampliam(self):
        casos = [
            com_transitorios(falha("NV_SOURCIFY"), ["NV_SOURCIFY"]),
            com_transitorios(falha("NV_SOURCIFY"), "NV_SOURCIFY"),
            com_transitorios(falha("NV_SOURCIFY"), None),
            com_transitorios(falha("NV_SOURCIFY"), {"NV_SOURCIFY": 1}),
            com_transitorios(falha("NV_SOURCIFY"), {"NV_SOURCIFY": None}),
            com_transitorios(falha("NV_SOURCIFY"), {"NV_SOURCIFY": "sourcify_sem_resposta_por_rede", 7: "goplus_code_2"}),
            com_transitorios(falha("NV_SOURCIFY"), GOPLUS_CODE_2),
            com_transitorios(falha("NV_SOURCIFY"), {"NV_SOURCIFY": "goplus_code_2"}),
            com_transitorios(falha("NV_SOURCIFY"), {"NV_SOURCIFY": "outra_origem"}),
            com_transitorios(falha("NV_GOPLUS_CODIGO"), {"NV_GOPLUS_CODIGO": "goplus_code_4011"}),
            com_transitorios(falha("NV_HONEYPOT_HEURISTICA"), {"NV_HONEYPOT_HEURISTICA": "honeypot_sem_resposta_por_rede"}),
            com_transitorios(falha("NV_GOPLUS_CAMPOS_NULOS"), SOURCIFY_POR_REDE),
        ]
        for resultado in casos:
            with self.subTest(resultado=resultado):
                self.assertIs(descobrir.nv_reavaliavel(resultado), False)
                self.assertIs(descobrir.tem_falha_de_rede(resultado), False)
                self.assertIs(descobrir.reavaliacao_recuperou(resultado), True)

    def test_transitorios_so_leem_dicionario_de_texto_para_texto(self):
        self.assertEqual(descobrir.nv_transitorios_de(transitoria(GOPLUS_CODE_2)), GOPLUS_CODE_2)
        self.assertEqual(descobrir.nv_transitorios_de(falha("NV_ERRO_REDE")), {})
        self.assertEqual(descobrir.nv_transitorios_de(com_transitorios(falha("NV_SOURCIFY"), {"NV_SOURCIFY": 1})), {})
        self.assertEqual(descobrir.nv_transitorios_de(None), {})

    def test_resultado_antigo_sem_a_chave_continua_como_antes(self):
        casos = [
            (falha("NV_ERRO_REDE"), True, True),
            (falha("NV_HOST_PARADO", "NV_GOPLUS_LIMITE"), True, True),
            (falha("NV_ERRO_REDE", "NV_SOURCIFY"), False, True),
            (falha("NV_SOURCIFY"), False, False),
            (falha("NV_GOPLUS_CODIGO"), False, False),
            (falha("NV_GOPLUS_CAMPOS_NULOS"), False, False),
            (dict(falha(descobrir.NV_LIQUIDEZ), falha_de_rede_token_pairs=True), True, True),
            (falha(descobrir.NV_LIQUIDEZ), False, False),
            (APROVADO, False, False),
        ]
        for resultado, reavaliavel, falha_de_rede in casos:
            with self.subTest(resultado=resultado):
                self.assertNotIn("nv_transitorios", resultado)
                self.assertIs(descobrir.nv_reavaliavel(resultado), reavaliavel)
                self.assertIs(descobrir.tem_falha_de_rede(resultado), falha_de_rede)

    def test_recuperado_quando_o_novo_resultado_perde_o_codigo_transitorio(self):
        casos = [
            (APROVADO_COM_CHAVE, True),
            (transitoria(GOPLUS_CODE_2), False),
            (transitoria(GOPLUS_CODE_5000), False),
            (transitoria(SOURCIFY_POR_GOPLUS, "NV_ERRO_REDE"), False),
            (transitoria(SOURCIFY_POR_REDE, "NV_HONEYPOT_HEURISTICA"), False),
            (com_transitorios(falha("NV_GOPLUS_CODIGO"), {}), True),
            (com_transitorios(falha("NV_SOURCIFY"), {}), True),
            (com_transitorios(falha("NV_GOPLUS_CAMPOS_NULOS"), {}), True),
        ]
        for resultado, recuperado in casos:
            with self.subTest(resultado=resultado):
                self.assertIs(descobrir.reavaliacao_recuperou(resultado), recuperado)


class TesteReavaliacaoDeTransitorios(BaseReavaliacao):
    def test_token_so_com_nv_sourcify_transitorio_e_reavaliado_e_recupera(self):
        cenario = CenarioReavaliacao({0: [transitoria(SOURCIFY_POR_REDE), APROVADO_COM_CHAVE]})
        alfa = cenario.chave(0)
        saida = self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        resultado = gate_ck["resultados"][alfa]
        self.assertEqual(resultado["veredito"], "APROVADO")
        self.assertEqual(resultado["tentativa_anterior"]["nv_transitorios"], SOURCIFY_POR_REDE)
        self.assertEqual(resultado["reavaliacao"]["motivos_anteriores"], ["NV_SOURCIFY"])
        self.assertIs(resultado["reavaliacao"]["recuperado"], True)
        self.assertEqual(gate_ck["reavaliados"], [alfa])
        self.assertEqual(gate_ck["recuperados"], [alfa])
        self.assertEqual(gate_ck["nao_reavaliados"], {})
        self.assert_chamadas_do_gate(cenario, run_id, {alfa: 2})
        self.assertIn("reavaliados por falha transitória: 1, recuperados: 1", saida)
        self.assertNotIn("falha de rede: 1", saida)
        self.assertIn(f"## 1. {alfa}", saida)
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
        self.assert_verificacao_ok(run_id)

    def test_derivados_de_rede_e_codigos_2_e_5000_sao_reavaliados_e_o_4011_nao(self):
        cenario = CenarioReavaliacao(
            {
                0: [transitoria(SOURCIFY_POR_GOPLUS, "NV_ERRO_REDE"), APROVADO_COM_CHAVE],
                3: [transitoria(CAMPOS_NULOS_POR_HONEYPOT, "NV_ERRO_REDE"), APROVADO_COM_CHAVE],
                4: [transitoria(GOPLUS_CODE_2), APROVADO_COM_CHAVE],
                5: [transitoria(GOPLUS_CODE_5000), APROVADO_COM_CHAVE],
                6: [com_transitorios(falha("NV_GOPLUS_CODIGO"), {}), APROVADO_COM_CHAVE],
            }
        )
        alfa, delta, epsilon, zeta, eta = (cenario.chave(indice) for indice in (0, 3, 4, 5, 6))
        self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [alfa, delta, epsilon, zeta])
        self.assertEqual(gate_ck["recuperados"], [alfa, delta, epsilon, zeta])
        self.assertEqual(gate_ck["resultados"][eta]["nao_verificado"], ["NV_GOPLUS_CODIGO"])
        self.assertNotIn("reavaliacao", gate_ck["resultados"][eta])
        self.assertEqual(gate_ck["nao_reavaliados"], {})
        self.assert_chamadas_do_gate(cenario, run_id, {alfa: 2, delta: 2, epsilon: 2, zeta: 2})
        self.assert_verificacao_ok(run_id)

    def test_nv_misto_transitorio_com_nao_transitorio_nao_e_reavaliado(self):
        cenario = CenarioReavaliacao({0: [transitoria(SOURCIFY_POR_REDE, "NV_HONEYPOT_HEURISTICA"), APROVADO_COM_CHAVE]})
        alfa = cenario.chave(0)
        self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [])
        self.assertEqual(gate_ck["nao_reavaliados"], {})
        self.assertEqual(gate_ck["resultados"][alfa]["nao_verificado"], ["NV_SOURCIFY", "NV_HONEYPOT_HEURISTICA"])
        self.assert_chamadas_do_gate(cenario, run_id, {})
        self.assert_verificacao_ok(run_id)

    def test_transitorios_fora_do_formato_ou_de_codigo_ausente_nao_reavaliam(self):
        cenario = CenarioReavaliacao(
            {
                0: [com_transitorios(falha("NV_SOURCIFY"), ["NV_SOURCIFY"]), APROVADO_COM_CHAVE],
                4: [com_transitorios(falha("NV_SOURCIFY"), GOPLUS_CODE_2), APROVADO_COM_CHAVE],
                5: [com_transitorios(falha("NV_SOURCIFY"), {"NV_SOURCIFY": 1}), APROVADO_COM_CHAVE],
            }
        )
        self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [])
        self.assertEqual(gate_ck["nao_reavaliados"], {})
        self.assert_chamadas_do_gate(cenario, run_id, {})
        self.assert_verificacao_ok(run_id)

    def test_resultado_antigo_sem_a_chave_segue_a_reavaliacao_de_rede(self):
        cenario = CenarioReavaliacao({0: [falha("NV_ERRO_REDE"), APROVADO], 4: [falha("NV_ERRO_REDE", "NV_SOURCIFY"), APROVADO]})
        alfa, epsilon = cenario.chave(0), cenario.chave(4)
        self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [alfa])
        self.assertEqual(gate_ck["resultados"][epsilon]["nao_verificado"], ["NV_ERRO_REDE", "NV_SOURCIFY"])
        self.assert_chamadas_do_gate(cenario, run_id, {alfa: 2})
        self.assert_verificacao_ok(run_id)

    def test_reavaliacao_que_continua_transitoria_nao_recupera(self):
        cenario = CenarioReavaliacao({0: [transitoria(GOPLUS_CODE_2), transitoria(GOPLUS_CODE_5000)]})
        alfa = cenario.chave(0)
        saida = self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        resultado = gate_ck["resultados"][alfa]
        self.assertEqual(resultado["nv_transitorios"], GOPLUS_CODE_5000)
        self.assertIs(resultado["reavaliacao"]["recuperado"], False)
        self.assertEqual(gate_ck["reavaliados"], [alfa])
        self.assertEqual(gate_ck["recuperados"], [])
        self.assertIn("reavaliados por falha transitória: 1, recuperados: 0)", saida)
        self.rodar_ok(cenario, "tudo", "--run-id", run_id)
        self.assert_chamadas_do_gate(cenario, run_id, {alfa: 2})
        self.assert_verificacao_ok(run_id)

    def test_reavaliacao_que_vira_outro_nv_recupera_como_ainda_nao_verificado(self):
        cenario = CenarioReavaliacao(
            {0: [transitoria(SOURCIFY_POR_GOPLUS, "NV_ERRO_REDE"), com_transitorios(falha("NV_SOURCIFY"), {})]}
        )
        alfa = cenario.chave(0)
        saida = self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["resultados"][alfa]["nao_verificado"], ["NV_SOURCIFY"])
        self.assertIs(gate_ck["resultados"][alfa]["reavaliacao"]["recuperado"], True)
        self.assertEqual(gate_ck["recuperados"], [alfa])
        self.assertIn(
            "reavaliados por falha transitória: 1, recuperados: 1 (0 com veredito APROVADO ou VETO, 1 ainda NAO_VERIFICADO por outro motivo)",
            saida,
        )
        resumo = comum.ler_json(descobrir.caminho_run(run_id, "resumo_llm.json"))
        self.assertEqual((resumo["funil"]["recuperados_rede_com_veredito"], resumo["funil"]["recuperados_rede_ainda_nao_verificados"]), (0, 1))
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
        self.assert_verificacao_ok(run_id)


class TesteHostsConsultadosNoGate(unittest.TestCase):
    def test_hosts_batem_com_as_urls_que_o_gate_e_o_descobrir_montam(self):
        endereco = "0x" + "ab" * 20
        for rede in comum.REDES:
            with self.subTest(rede=rede):
                urls = [gate.url_goplus(rede, endereco), gate.url_honeypot(rede, endereco), gate.url_sourcify(rede, endereco)]
                urls.append(universo.url_dex_token_pairs(rede, endereco))
                urls.extend(comum.REDES[rede]["rpcs"])
                esperados = sorted({hostname(url) for url in urls if url is not None})
                self.assertEqual(descobrir.hosts_consultados_no_gate(rede), esperados)

    def test_honeypot_fica_fora_da_rede_sem_cobertura_e_rpc_e_so_da_propria_rede(self):
        arbitrum = descobrir.hosts_consultados_no_gate("arbitrum")
        self.assertNotIn("api.honeypot.is", arbitrum)
        self.assertIn("api.honeypot.is", descobrir.hosts_consultados_no_gate("bsc"))
        self.assertIn(hostname(RPC_ARBITRUM), arbitrum)
        self.assertNotIn(hostname(RPC_ETHEREUM), arbitrum)

    def test_motivo_de_host_parado_tem_hosts_ordenados_e_separados_por_virgula(self):
        self.assertEqual(descobrir.motivo_host_parado([GOPLUS]), "host parado no processo: api.gopluslabs.io")
        self.assertEqual(
            descobrir.motivo_host_parado(["sourcify.dev", GOPLUS, "sourcify.dev"]),
            "host parado no processo: api.gopluslabs.io, sourcify.dev",
        )
        self.assertEqual(descobrir.hosts_do_motivo_host_parado("host parado no processo: api.gopluslabs.io, sourcify.dev"), [GOPLUS, "sourcify.dev"])
        self.assertIsNone(descobrir.hosts_do_motivo_host_parado(descobrir.MOTIVO_SEM_ORCAMENTO_GOPLUS))
        self.assertIsNone(descobrir.hosts_do_motivo_host_parado(None))


class TesteHostParadoNaoGastaReavaliacao(BaseReavaliacao):
    def test_goplus_parado_no_processo_deixa_os_tokens_em_nao_reavaliados_sem_chamada_nova(self):
        tokens = tokens_padrao()
        fixtures = self.criar_fixtures([limites_seguidos(url_goplus("arbitrum", tokens[0]["endereco"]))])
        cenario = CenarioComParada(
            {4: [falha("NV_ERRO_REDE"), APROVADO_COM_CHAVE], 5: [transitoria(GOPLUS_CODE_5000), APROVADO_COM_CHAVE]},
            paradas_no_gate={0: ("GET", url_goplus("arbitrum", tokens[0]["endereco"]))},
        )
        alfa, epsilon, zeta = cenario.chave(0), cenario.chave(4), cenario.chave(5)
        codigo, saida = self.rodar(cenario, "tudo", fixtures=fixtures)
        self.assertEqual(codigo, 0, saida)
        run_id = self.ultima_run()
        self.assertEqual(descobrir.ler_estado(run_id)["estagios"]["gate"]["estado"], "concluido")
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["resultados"][alfa]["nao_verificado"], ["NV_HOST_PARADO"])
        motivo = "host parado no processo: api.gopluslabs.io"
        self.assertEqual(gate_ck["nao_reavaliados"], {alfa: motivo, epsilon: motivo, zeta: motivo})
        self.assertEqual(gate_ck["reavaliados"], [])
        self.assertEqual(gate_ck["recuperados"], [])
        for chave in (alfa, epsilon, zeta):
            self.assertNotIn("reavaliacao", gate_ck["resultados"][chave])
            self.assertNotIn("tentativa_anterior", gate_ck["resultados"][chave])
        self.assert_chamadas_do_gate(cenario, run_id, {})
        registro = descobrir.registro_estagio(self.execucoes(), run_id, "gate")
        self.assertEqual(registro["hosts_parados"], [GOPLUS])
        self.assertEqual((registro["contagens"]["reavaliados"], registro["contagens"]["recuperados"]), (0, 0))
        self.assertIn("reavaliados por falha transitória: 0, recuperados: 0, sem reavaliação por host parado no processo: 3)", saida)
        self.assertNotIn("orçamento GoPlus esgotado", saida)
        resumo = comum.ler_json(descobrir.caminho_run(run_id, "resumo_llm.json"))
        self.assertEqual((resumo["funil"]["sem_reavaliacao_host_parado"], resumo["funil"]["sem_reavaliacao_orcamento_goplus"]), (3, 0))
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
        self.rodar_ok(cenario, "tudo", "--run-id", run_id)
        self.assert_chamadas_do_gate(cenario, run_id, {})
        self.assert_verificacao_ok(run_id)

    def test_rpc_parado_de_outra_rede_nao_impede_e_o_da_propria_rede_impede(self):
        fixtures = self.criar_fixtures([limites_seguidos(RPC_ETHEREUM, "POST", CORPO_RPC)])
        cenario = CenarioComParada({0: [falha("NV_ERRO_REDE"), APROVADO_COM_CHAVE]}, paradas_no_gate={2: ("POST", RPC_ETHEREUM)})
        alfa, gama = cenario.chave(0), cenario.chave(2)
        codigo, saida = self.rodar(cenario, "tudo", fixtures=fixtures)
        self.assertEqual(codigo, 0, saida)
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [alfa])
        self.assertEqual(gate_ck["recuperados"], [alfa])
        self.assertEqual(gate_ck["resultados"][alfa]["veredito"], "APROVADO")
        self.assertEqual(gate_ck["resultados"][alfa]["reavaliacao"]["hosts_parados_no_processo"], [hostname(RPC_ETHEREUM)])
        self.assertEqual(gate_ck["resultados"][gama]["nao_verificado"], ["NV_HOST_PARADO"])
        self.assertEqual(gate_ck["nao_reavaliados"], {gama: "host parado no processo: ethereum-rpc.publicnode.com"})
        self.assert_chamadas_do_gate(cenario, run_id, {alfa: 2})
        self.assertIn(
            "reavaliados por falha transitória: 1, recuperados: 1 (1 com veredito APROVADO ou VETO, 0 ainda NAO_VERIFICADO por outro motivo), "
            "sem reavaliação por host parado no processo: 1)",
            saida,
        )
        self.assert_verificacao_ok(run_id)

    def test_dexscreener_parado_impede_a_reavaliacao_do_token_pairs(self):
        tokens = tokens_padrao()
        fixtures = self.criar_fixtures([limites_seguidos(url_token_pairs("arbitrum", tokens[0]["endereco"]))])
        cenario = CenarioComParada({}, parada_no_token_pairs=0)
        alfa = cenario.chave(0)
        codigo, saida = self.rodar(cenario, "tudo", fixtures=fixtures)
        self.assertEqual(codigo, 0, saida)
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        self.assertIs(gate_ck["resultados"][alfa]["falha_de_rede_token_pairs"], True)
        self.assertEqual(gate_ck["nao_reavaliados"], {alfa: "host parado no processo: api.dexscreener.com"})
        self.assertEqual(gate_ck["reavaliados"], [])
        self.assertEqual(cenario.chamadas["pares:" + alfa], 1)
        self.assert_verificacao_ok(run_id)

    def test_host_parado_e_retomada_em_processo_novo_reavalia_e_sai_de_nao_reavaliados(self):
        fixtures = self.criar_fixtures([limites_seguidos(RPC_ARBITRUM, "POST", CORPO_RPC)])
        cenario = CenarioComParada(
            {5: [falha("NV_ERRO_REDE"), descobrir.OrcamentoEsgotado("gate", "prazo sintético"), APROVADO_COM_CHAVE]},
            paradas_no_gate={0: ("POST", RPC_ARBITRUM)},
        )
        alfa, zeta = cenario.chave(0), cenario.chave(5)
        for estagio in ("coletar", "universo", "sinal"):
            codigo, saida = self.rodar(cenario, estagio, fixtures=fixtures)
            self.assertEqual(codigo, 0, saida)
        run_id = self.ultima_run()
        codigo, saida = self.rodar(cenario, "gate", fixtures=fixtures)
        self.assertEqual(codigo, 3, saida)
        parcial = descobrir.ler_checkpoint(run_id, "gate.parcial.json")
        self.assertEqual(parcial["nao_reavaliados"], {alfa: "host parado no processo: arb1.arbitrum.io"})
        self.assertEqual(parcial["reavaliados"], [])
        self.assertEqual(parcial["resultados"][alfa]["nao_verificado"], ["NV_HOST_PARADO"])
        self.assertEqual((cenario.chamadas["gate:" + alfa], cenario.chamadas["gate:" + zeta]), (1, 2))
        codigo, saida = self.rodar(cenario, "gate", "--run-id", run_id, fixtures=fixtures)
        self.assertEqual(codigo, 0, saida)
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [alfa, zeta])
        self.assertEqual(gate_ck["recuperados"], [alfa, zeta])
        self.assertEqual(gate_ck["nao_reavaliados"], {})
        self.assertEqual(gate_ck["resultados"][alfa]["veredito"], "APROVADO")
        self.assertEqual(gate_ck["resultados"][alfa]["tentativa_anterior"]["nao_verificado"], ["NV_HOST_PARADO"])
        self.assertEqual(gate_ck["resultados"][alfa]["reavaliacao"]["hosts_parados_no_processo"], [])
        self.assertEqual((cenario.chamadas["gate:" + alfa], cenario.chamadas["gate:" + zeta]), (2, 3))
        codigo, saida = self.rodar(cenario, "tudo", "--run-id", run_id, fixtures=fixtures)
        self.assertEqual(codigo, 0, saida)
        self.assertEqual((cenario.chamadas["gate:" + alfa], cenario.chamadas["gate:" + zeta]), (2, 3))
        self.assert_verificacao_ok(run_id)

    def test_orcamento_goplus_esgotado_prevalece_sobre_host_parado(self):
        fixtures = self.criar_fixtures([limites_seguidos(RPC_ETHEREUM, "POST", CORPO_RPC)])
        cenario = CenarioComParada({0: [falha("NV_ERRO_REDE"), APROVADO_COM_CHAVE]}, paradas_no_gate={2: ("POST", RPC_ETHEREUM)})
        parar = cenario.gate_extra

        def parar_e_zerar_goplus(cliente, contexto, orcamento):
            orcamento["goplus"] = 0
            parar(cliente, contexto, orcamento)

        cenario.gate_extra = parar_e_zerar_goplus
        alfa, gama = cenario.chave(0), cenario.chave(2)
        codigo, saida = self.rodar(cenario, "tudo", fixtures=fixtures)
        self.assertEqual(codigo, 0, saida)
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["nao_reavaliados"], {alfa: descobrir.MOTIVO_SEM_ORCAMENTO_GOPLUS, gama: descobrir.MOTIVO_SEM_ORCAMENTO_GOPLUS})
        self.assertIn("sem reavaliação por orçamento GoPlus esgotado: 2", saida)
        self.assertNotIn("sem reavaliação por host parado", saida)
        self.assert_verificacao_ok(run_id)


class TesteVerificarFunilComTransitoriosEHostParado(BaseReavaliacao):
    def run_mista(self) -> Tuple[str, Dict[str, str]]:
        fixtures = self.criar_fixtures([limites_seguidos(RPC_ETHEREUM, "POST", CORPO_RPC)])
        cenario = CenarioComParada(
            {
                0: [transitoria(SOURCIFY_POR_GOPLUS, "NV_ERRO_REDE"), APROVADO_COM_CHAVE],
                4: [transitoria(GOPLUS_CODE_2), transitoria(GOPLUS_CODE_2)],
                5: [com_transitorios(falha("NV_SOURCIFY"), {}), APROVADO_COM_CHAVE],
            },
            paradas_no_gate={2: ("POST", RPC_ETHEREUM)},
        )
        codigo, saida = self.rodar(cenario, "tudo", fixtures=fixtures)
        self.assertEqual(codigo, 0, saida)
        nomes = {nome: cenario.chave(indice) for nome, indice in (("alfa", 0), ("beta", 1), ("gama", 2), ("epsilon", 4), ("zeta", 5))}
        return self.ultima_run(), nomes

    def verificar_adulterado(self, run_id: str, alterar: Callable[[Dict[str, Any]], None]) -> Tuple[bool, List[str]]:
        original = self.gate_ck(run_id)
        adulterado = json.loads(json.dumps(original))
        alterar(adulterado)
        descobrir.gravar_checkpoint(run_id, "gate.json", adulterado)
        try:
            return verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())
        finally:
            descobrir.gravar_checkpoint(run_id, "gate.json", original)

    def test_run_integra_com_transitorios_e_host_parado_passa(self):
        run_id, nomes = self.run_mista()
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [nomes["alfa"], nomes["epsilon"]])
        self.assertEqual(gate_ck["recuperados"], [nomes["alfa"]])
        self.assertEqual(gate_ck["nao_reavaliados"], {nomes["gama"]: "host parado no processo: ethereum-rpc.publicnode.com"})
        self.assertEqual(gate_ck["resultados"][nomes["zeta"]]["nao_verificado"], ["NV_SOURCIFY"])
        self.assert_verificacao_ok(run_id)

    def test_adulteracoes_de_transitorios_e_de_host_parado_sao_recusadas(self):
        run_id, nomes = self.run_mista()
        alfa, beta, gama, epsilon, zeta = (nomes[nome] for nome in ("alfa", "beta", "gama", "epsilon", "zeta"))
        motivo_gama = descobrir.motivo_host_parado([hostname(RPC_ETHEREUM)])

        def host_parado_em_token_vetado(gate_ck):
            gate_ck["nao_reavaliados"][beta] = descobrir.motivo_host_parado([GOPLUS])

        def host_parado_em_nv_nao_reavaliavel(gate_ck):
            gate_ck["nao_reavaliados"][zeta] = motivo_gama

        def reavaliado_e_nao_reavaliado(gate_ck):
            gate_ck["nao_reavaliados"][alfa] = motivo_gama

        def anterior_sem_transitorios(gate_ck):
            gate_ck["resultados"][alfa]["tentativa_anterior"]["nv_transitorios"] = {}

        def anterior_com_transitorios_fora_do_formato(gate_ck):
            gate_ck["resultados"][alfa]["tentativa_anterior"]["nv_transitorios"] = ["NV_SOURCIFY"]

        def anterior_com_origem_trocada(gate_ck):
            gate_ck["resultados"][epsilon]["tentativa_anterior"]["nv_transitorios"] = {"NV_GOPLUS_CODIGO": "goplus_code_4011"}

        def anterior_com_codigo_nao_transitorio(gate_ck):
            anterior = gate_ck["resultados"][alfa]["tentativa_anterior"]
            anterior["nao_verificado"] = anterior["nao_verificado"] + ["NV_HONEYPOT_HEURISTICA"]
            gate_ck["resultados"][alfa]["reavaliacao"]["motivos_anteriores"] = list(anterior["nao_verificado"])

        def host_que_o_gate_nao_consulta(gate_ck):
            gate_ck["nao_reavaliados"][gama] = descobrir.motivo_host_parado([hostname(RPC_ARBITRUM)])

        def host_que_nao_parou(gate_ck):
            gate_ck["nao_reavaliados"][gama] = descobrir.motivo_host_parado([GOPLUS])

        def motivo_de_host_fora_do_formato(gate_ck):
            gate_ck["nao_reavaliados"][gama] = "host parado no processo: ethereum-rpc.publicnode.com, ethereum-rpc.publicnode.com"

        def motivo_de_host_vazio(gate_ck):
            gate_ck["nao_reavaliados"][gama] = "host parado no processo: "

        def transitorio_esquecido(gate_ck):
            del gate_ck["nao_reavaliados"][gama]

        def recuperado_que_continua_transitorio(gate_ck):
            gate_ck["recuperados"].append(epsilon)

        def recuperado_mentiroso(gate_ck):
            gate_ck["resultados"][epsilon]["reavaliacao"]["recuperado"] = True

        casos = [
            (host_parado_em_token_vetado, "sem resultado NAO_VERIFICADO reavaliável"),
            (host_parado_em_nv_nao_reavaliavel, "sem resultado NAO_VERIFICADO reavaliável"),
            (reavaliado_e_nao_reavaliado, "em reavaliados e em nao_reavaliados"),
            (anterior_sem_transitorios, "não era NAO_VERIFICADO reavaliável"),
            (anterior_com_transitorios_fora_do_formato, "não era NAO_VERIFICADO reavaliável"),
            (anterior_com_origem_trocada, "não era NAO_VERIFICADO reavaliável"),
            (anterior_com_codigo_nao_transitorio, "não era NAO_VERIFICADO reavaliável"),
            (host_que_o_gate_nao_consulta, "host parado que o gate não consulta para o token"),
            (host_que_nao_parou, "host que não consta como parado no registro do gate"),
            (motivo_de_host_fora_do_formato, "motivo de host parado fora do formato"),
            (motivo_de_host_vazio, "motivo de host parado fora do formato"),
            (transitorio_esquecido, "reavaliável sem reavaliação e sem motivo em nao_reavaliados"),
            (recuperado_que_continua_transitorio, "recuperados do gate.json não conferem"),
            (recuperado_mentiroso, "reavaliacao.recuperado diferente do resultado"),
        ]
        for alterar, trecho in casos:
            with self.subTest(adulteracao=alterar.__name__):
                ok, erros = self.verificar_adulterado(run_id, alterar)
                self.assertFalse(ok)
                self.assertTrue(any(trecho in erro for erro in erros), erros)
        self.assert_verificacao_ok(run_id)


if __name__ == "__main__":
    unittest.main()
