from __future__ import annotations

import json
import unittest
from typing import Any, Callable, Dict, List, Optional, Tuple
from unittest import mock

from test_descobrir import BaseDescoberta, CenarioFalso, Relogio, sinal_rank_correto, tokens_padrao, url_token_pairs

import comum
import descobrir
import http_util
import linguagem
import verificar_funil

APROVADO = {"veredito": "APROVADO", "vetos": [], "nao_verificado": []}
CHAVE_FORA_DA_FILA = comum.asset_key("ethereum", "0x" + "7e" * 20)


def falha(*codigos: str) -> Dict[str, Any]:
    return {"veredito": "NAO_VERIFICADO", "vetos": [], "nao_verificado": list(codigos)}


def url_goplus(endereco: str) -> str:
    return f"https://api.gopluslabs.io/api/v1/token_security/42161?contract_addresses={endereco}"


class CenarioReavaliacao(CenarioFalso):
    def __init__(self, roteiro_gate: Dict[int, List[Any]], roteiro_pares: Optional[Dict[int, List[Any]]] = None):
        tokens = tokens_padrao()
        tokens[2]["veredito"] = "VETO"
        super().__init__(tokens)
        self.roteiro_gate = {tokens[indice]["asset_key"]: passos for indice, passos in roteiro_gate.items()}
        self.roteiro_pares = {tokens[indice]["asset_key"]: passos for indice, passos in (roteiro_pares or {}).items()}

    def chave(self, indice: int) -> str:
        return self.tokens[indice]["asset_key"]

    @staticmethod
    def _passo(passos: List[Any], chamada: int) -> Any:
        passo = passos[min(chamada, len(passos)) - 1]
        if isinstance(passo, BaseException):
            raise passo
        return passo

    def executar_gate(self, cliente, contexto, orcamento) -> Dict[str, Any]:
        base = super().executar_gate(cliente, contexto, orcamento)
        chave = contexto["asset_key"]
        passos = self.roteiro_gate.get(chave)
        if not passos:
            return base
        return dict(base, **self._passo(passos, self.chamadas["gate:" + chave]))

    def pares_completos(self, cliente, rede, endereco, protocolo, cache=True) -> Dict[str, Any]:
        chave = comum.asset_key(rede, endereco)
        self.chamadas["pares:" + chave] += 1
        passos = self.roteiro_pares.get(chave)
        if passos:
            self._passo(passos, self.chamadas["pares:" + chave])
        return super().pares_completos(cliente, rede, endereco, protocolo, cache=cache)


class BaseReavaliacao(BaseDescoberta):
    def rodar_ok(self, cenario: CenarioFalso, *argv: str, relogio: Any = None) -> str:
        codigo, saida = self.rodar(cenario, *argv, relogio=relogio)
        self.assertEqual(codigo, 0, saida)
        return saida

    def preparar_ate_sinal(self, cenario: CenarioFalso) -> str:
        for estagio in ("coletar", "universo", "sinal"):
            self.rodar_ok(cenario, estagio)
        return self.ultima_run()

    def gate_ck(self, run_id: str) -> Dict[str, Any]:
        return descobrir.ler_checkpoint(run_id, "gate.json")

    def contagens_gate(self, run_id: str) -> Dict[str, Any]:
        return descobrir.registro_estagio(self.execucoes(), run_id, "gate")["contagens"]

    def assert_verificacao_ok(self, run_id: str) -> None:
        ok, erros = verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())
        self.assertTrue(ok, erros)

    def assert_chamadas_do_gate(self, cenario: CenarioFalso, run_id: str, esperadas: Dict[str, int]) -> None:
        for chave in self.gate_ck(run_id)["fila"]:
            self.assertEqual(cenario.chamadas["gate:" + chave], esperadas.get(chave, 1), chave)


class TestePredicadosDeRede(BaseReavaliacao):
    def test_so_nao_verificado_sem_veto_com_todos_os_codigos_de_rede_e_reavaliavel(self):
        casos = [
            (falha("NV_ERRO_REDE"), True),
            (falha("NV_HOST_PARADO", "NV_GOPLUS_LIMITE"), True),
            (falha("NV_ERRO_REDE", "NV_SOURCIFY"), False),
            (falha(), False),
            (dict(falha("NV_ERRO_REDE"), veredito="VETO", vetos=["G_HONEYPOT_SIMULADO"]), False),
            (dict(falha("NV_ERRO_REDE"), vetos=["G_HONEYPOT_SIMULADO"]), False),
            (APROVADO, False),
            (falha(descobrir.NV_LIQUIDEZ), False),
            (dict(falha(descobrir.NV_LIQUIDEZ), falha_de_rede_token_pairs=True), True),
            (dict(falha(descobrir.NV_LIQUIDEZ, "NV_SOURCIFY"), falha_de_rede_token_pairs=True), False),
            (dict(falha("NV_ERRO_REDE"), nao_verificado="NV_ERRO_REDE"), False),
            (None, False),
        ]
        for resultado, esperado in casos:
            with self.subTest(resultado=resultado):
                self.assertIs(descobrir.nv_reavaliavel(resultado), esperado)

    def test_recuperado_e_quem_deixou_de_ter_falha_de_rede(self):
        casos = [
            (APROVADO, True),
            (dict(falha("NV_ERRO_REDE"), veredito="VETO", vetos=["G_HONEYPOT_SIMULADO"]), True),
            (falha("NV_SOURCIFY"), True),
            (falha("NV_ERRO_REDE"), False),
            (falha("NV_ERRO_REDE", "NV_SOURCIFY"), False),
            (dict(falha(descobrir.NV_LIQUIDEZ), falha_de_rede_token_pairs=True), False),
            ({"veredito": "OUTRO"}, False),
        ]
        for resultado, esperado in casos:
            with self.subTest(resultado=resultado):
                self.assertIs(descobrir.reavaliacao_recuperou(resultado), esperado)


class TesteReavaliacaoNoFimDoGate(BaseReavaliacao):
    def test_falha_de_rede_no_primeiro_passe_e_sucesso_na_reavaliacao(self):
        cenario = CenarioReavaliacao({0: [falha("NV_ERRO_REDE"), APROVADO]})
        alfa = cenario.chave(0)
        saida = self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        resultado = gate_ck["resultados"][alfa]
        self.assertEqual(resultado["veredito"], "APROVADO")
        self.assertEqual(resultado["tentativa_anterior"]["veredito"], "NAO_VERIFICADO")
        self.assertEqual(resultado["tentativa_anterior"]["nao_verificado"], ["NV_ERRO_REDE"])
        self.assertNotIn("tentativa_anterior", resultado["tentativa_anterior"])
        self.assertEqual(resultado["reavaliacao"]["motivos_anteriores"], ["NV_ERRO_REDE"])
        self.assertEqual(resultado["reavaliacao"]["instante"], comum.agora_utc())
        self.assertIs(resultado["reavaliacao"]["recuperado"], True)
        self.assertEqual(gate_ck["reavaliados"], [alfa])
        self.assertEqual(gate_ck["recuperados"], [alfa])
        self.assertEqual(gate_ck["nao_reavaliados"], {})
        self.assert_chamadas_do_gate(cenario, run_id, {alfa: 2})
        contagens = self.contagens_gate(run_id)
        self.assertEqual((contagens["reavaliados"], contagens["recuperados"]), (1, 1))
        self.assertEqual(contagens["aprovados_top"], 3)
        self.assertIn(f"## 1. {alfa}", saida)
        self.assertIn("reavaliados por falha transitória: 1, recuperados: 1", saida)
        self.assertIn("reavaliados 1", saida)
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
        resumo = comum.ler_json(descobrir.caminho_run(run_id, "resumo_llm.json"))
        self.assertEqual((resumo["funil"]["reavaliados_rede"], resumo["funil"]["recuperados_rede"]), (1, 1))
        self.assert_verificacao_ok(run_id)

    def test_excecoes_http_gravam_status_e_detalhe_e_sao_reavaliadas(self):
        tokens = tokens_padrao()
        cenario = CenarioReavaliacao(
            {
                0: [http_util.ErroHttp(503, url_goplus(tokens[0]["endereco"]), "corpo sintetico da resposta"), APROVADO],
                4: [http_util.HostParado("api.gopluslabs.io"), APROVADO],
                5: [http_util.ErroHttp(None, url_goplus(tokens[5]["endereco"]), "falha de rede: URLError"), APROVADO],
            }
        )
        alfa, epsilon, zeta = cenario.chave(0), cenario.chave(4), cenario.chave(5)
        self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        resultados = self.gate_ck(run_id)["resultados"]
        anterior_alfa = resultados[alfa]["tentativa_anterior"]
        self.assertEqual(anterior_alfa["nao_verificado"], ["NV_ERRO_REDE"])
        self.assertEqual(anterior_alfa["erro_http"], {"tipo": "ErroHttp", "status": 503, "detalhe": "HTTP 503 em api.gopluslabs.io"})
        self.assertEqual(anterior_alfa["erro"], "HTTP 503 em api.gopluslabs.io")
        self.assertNotIn("corpo sintetico", json.dumps(resultados[alfa]))
        anterior_epsilon = resultados[epsilon]["tentativa_anterior"]
        self.assertEqual(anterior_epsilon["nao_verificado"], ["NV_HOST_PARADO"])
        self.assertEqual(
            anterior_epsilon["erro_http"],
            {"tipo": "HostParado", "status": None, "detalhe": "host parado após limites seguidos: api.gopluslabs.io"},
        )
        anterior_zeta = resultados[zeta]["tentativa_anterior"]
        self.assertEqual(anterior_zeta["erro_http"]["status"], None)
        self.assertEqual(anterior_zeta["erro_http"]["motivo"], "falha de rede: URLError")
        for chave in (alfa, epsilon, zeta):
            self.assertEqual(resultados[chave]["veredito"], "APROVADO")
        self.assertEqual(self.gate_ck(run_id)["reavaliados"], [alfa, epsilon, zeta])
        self.assert_verificacao_ok(run_id)

    def test_falha_nas_duas_tentativas_fica_nao_verificado_com_uma_tentativa_anterior(self):
        cenario = CenarioReavaliacao({0: [falha("NV_ERRO_REDE"), falha("NV_GOPLUS_LIMITE")]})
        alfa = cenario.chave(0)
        saida = self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        resultado = self.gate_ck(run_id)["resultados"][alfa]
        self.assertEqual(resultado["veredito"], "NAO_VERIFICADO")
        self.assertEqual(resultado["nao_verificado"], ["NV_GOPLUS_LIMITE"])
        self.assertEqual(resultado["tentativa_anterior"]["nao_verificado"], ["NV_ERRO_REDE"])
        self.assertNotIn("tentativa_anterior", resultado["tentativa_anterior"])
        self.assertNotIn("reavaliacao", resultado["tentativa_anterior"])
        self.assertIs(resultado["reavaliacao"]["recuperado"], False)
        self.assertEqual(self.gate_ck(run_id)["reavaliados"], [alfa])
        self.assertEqual(self.gate_ck(run_id)["recuperados"], [])
        self.assertEqual((self.contagens_gate(run_id)["reavaliados"], self.contagens_gate(run_id)["recuperados"]), (1, 0))
        self.assertIn("reavaliados por falha transitória: 1, recuperados: 0", saida)
        self.assertNotIn(f". {alfa}", saida)
        finais = {linha.get("asset_key"): linha["estagio_final"] for linha in self.candidatos(run_id)}
        self.assertEqual(finais[alfa], "NAO_VERIFICADO")
        self.rodar_ok(cenario, "tudo", "--run-id", run_id)
        self.assert_chamadas_do_gate(cenario, run_id, {alfa: 2})
        self.assert_verificacao_ok(run_id)

    def test_funil_separa_recuperados_com_veredito_dos_que_seguem_nao_verificados(self):
        cenario = CenarioReavaliacao({0: [falha("NV_ERRO_REDE"), falha("NV_GOPLUS_CODIGO")], 4: [falha("NV_HOST_PARADO"), APROVADO]})
        alfa, epsilon = cenario.chave(0), cenario.chave(4)
        saida = self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["recuperados"], [alfa, epsilon])
        self.assertEqual(gate_ck["resultados"][alfa]["veredito"], "NAO_VERIFICADO")
        self.assertEqual(gate_ck["resultados"][alfa]["nao_verificado"], ["NV_GOPLUS_CODIGO"])
        self.assertIn(
            "reavaliados por falha transitória: 2, recuperados: 2 (1 com veredito APROVADO ou VETO, 1 ainda NAO_VERIFICADO por outro motivo)",
            saida,
        )
        resumo = comum.ler_json(descobrir.caminho_run(run_id, "resumo_llm.json"))
        self.assertEqual(
            (resumo["funil"]["recuperados_rede_com_veredito"], resumo["funil"]["recuperados_rede_ainda_nao_verificados"]), (1, 1)
        )
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
        self.assert_verificacao_ok(run_id)

    def test_funil_sem_recuperados_nao_mostra_a_separacao(self):
        cenario = CenarioReavaliacao({0: [falha("NV_ERRO_REDE"), falha("NV_ERRO_REDE")]})
        saida = self.rodar_ok(cenario, "tudo")
        self.assertIn("reavaliados por falha transitória: 1, recuperados: 0)", saida)
        resumo = comum.ler_json(descobrir.caminho_run(self.ultima_run(), "resumo_llm.json"))
        self.assertEqual(
            (resumo["funil"]["recuperados_rede_com_veredito"], resumo["funil"]["recuperados_rede_ainda_nao_verificados"]), (0, 0)
        )


class TesteReavaliacaoComOrcamentos(BaseReavaliacao):
    def test_orcamento_de_tempo_esgotado_entre_reavaliacoes_e_retomada_sem_repetir(self):
        cenario = CenarioReavaliacao({0: [falha("NV_ERRO_REDE"), APROVADO], 4: [falha("NV_HOST_PARADO"), APROVADO]})
        alfa, epsilon = cenario.chave(0), cenario.chave(4)
        run_id = self.preparar_ate_sinal(cenario)
        relogio = Relogio()

        def avancar_na_reavaliacao(_cliente, contexto, _orcamento):
            if cenario.chamadas["gate:" + contexto["asset_key"]] == 2:
                relogio.valor += 500.0

        cenario.gate_extra = avancar_na_reavaliacao
        codigo, saida = self.rodar(cenario, "gate", relogio=relogio)
        self.assertEqual(codigo, 3, saida)
        self.assertIn(f"rode de novo: descobrir.py gate --run-id {run_id}", saida)
        self.assertEqual(descobrir.ler_estado(run_id)["estagios"]["gate"]["estado"], "parcial")
        parcial = descobrir.ler_checkpoint(run_id, "gate.parcial.json")
        self.assertEqual(parcial["reavaliados"], [alfa])
        self.assertEqual(parcial["resultados"][alfa]["veredito"], "APROVADO")
        self.assertEqual(parcial["resultados"][epsilon]["nao_verificado"], ["NV_HOST_PARADO"])
        self.assertNotIn("reavaliacao", parcial["resultados"][epsilon])
        self.assertEqual(cenario.chamadas["gate:" + epsilon], 1)
        cenario.gate_extra = None
        self.rodar_ok(cenario, "gate", "--run-id", run_id)
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [alfa, epsilon])
        self.assertEqual(gate_ck["recuperados"], [alfa, epsilon])
        self.assertEqual(cenario.chamadas["executar_gate"], len(gate_ck["fila"]) + 2)
        self.assert_chamadas_do_gate(cenario, run_id, {alfa: 2, epsilon: 2})
        self.assertEqual(gate_ck["resultados"][epsilon]["tentativa_anterior"]["nao_verificado"], ["NV_HOST_PARADO"])
        self.rodar_ok(cenario, "tudo", "--run-id", run_id)
        self.assert_chamadas_do_gate(cenario, run_id, {alfa: 2, epsilon: 2})
        self.assert_verificacao_ok(run_id)

    def test_falha_nas_duas_tentativas_com_interrupcao_nao_reavalia_de_novo_na_retomada(self):
        cenario = CenarioReavaliacao(
            {0: [falha("NV_ERRO_REDE"), falha("NV_ERRO_REDE"), APROVADO], 4: [falha("NV_HOST_PARADO"), APROVADO]}
        )
        alfa, epsilon = cenario.chave(0), cenario.chave(4)
        run_id = self.preparar_ate_sinal(cenario)
        relogio = Relogio()

        def avancar_na_reavaliacao(_cliente, contexto, _orcamento):
            if cenario.chamadas["gate:" + contexto["asset_key"]] == 2:
                relogio.valor += 500.0

        cenario.gate_extra = avancar_na_reavaliacao
        codigo, saida = self.rodar(cenario, "gate", relogio=relogio)
        self.assertEqual(codigo, 3, saida)
        parcial = descobrir.ler_checkpoint(run_id, "gate.parcial.json")
        self.assertEqual(parcial["reavaliados"], [alfa])
        self.assertEqual(parcial["resultados"][alfa]["nao_verificado"], ["NV_ERRO_REDE"])
        self.assertEqual(cenario.chamadas["gate:" + epsilon], 1)
        cenario.gate_extra = None
        self.rodar_ok(cenario, "gate", "--run-id", run_id)
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [alfa, epsilon])
        self.assertEqual(gate_ck["recuperados"], [epsilon])
        self.assertEqual(gate_ck["resultados"][alfa]["veredito"], "NAO_VERIFICADO")
        self.assertEqual(gate_ck["resultados"][alfa]["tentativa_anterior"]["nao_verificado"], ["NV_ERRO_REDE"])
        self.assert_chamadas_do_gate(cenario, run_id, {alfa: 2, epsilon: 2})
        self.rodar_ok(cenario, "tudo", "--run-id", run_id)
        self.assert_chamadas_do_gate(cenario, run_id, {alfa: 2, epsilon: 2})
        self.assert_verificacao_ok(run_id)

    def test_falha_antes_da_interrupcao_e_reavaliada_na_retomada(self):
        cenario = CenarioReavaliacao({0: [falha("NV_GOPLUS_LIMITE"), APROVADO]})
        alfa = cenario.chave(0)
        run_id = self.preparar_ate_sinal(cenario)
        relogio = Relogio()

        def avancar(_cliente, _contexto, _orcamento):
            relogio.valor += 300.0

        cenario.gate_extra = avancar
        codigo, saida = self.rodar(cenario, "gate", relogio=relogio)
        self.assertEqual(codigo, 3, saida)
        parcial = descobrir.ler_checkpoint(run_id, "gate.parcial.json")
        self.assertEqual(parcial["resultados"][alfa]["nao_verificado"], ["NV_GOPLUS_LIMITE"])
        self.assertEqual(parcial["reavaliados"], [])
        cenario.gate_extra = None
        self.rodar_ok(cenario, "gate", "--run-id", run_id)
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [alfa])
        self.assertEqual(gate_ck["resultados"][alfa]["veredito"], "APROVADO")
        self.assert_chamadas_do_gate(cenario, run_id, {alfa: 2})

    def test_interrupcao_dentro_da_reavaliacao_nao_registra_e_a_retomada_reavalia_uma_vez(self):
        cenario = CenarioReavaliacao(
            {0: [falha("NV_ERRO_REDE"), descobrir.OrcamentoEsgotado("gate", "prazo sintético"), APROVADO]}
        )
        alfa = cenario.chave(0)
        run_id = self.preparar_ate_sinal(cenario)
        codigo, saida = self.rodar(cenario, "gate")
        self.assertEqual(codigo, 3, saida)
        parcial = descobrir.ler_checkpoint(run_id, "gate.parcial.json")
        self.assertEqual(parcial["reavaliados"], [])
        self.assertEqual(parcial["resultados"][alfa]["nao_verificado"], ["NV_ERRO_REDE"])
        self.assertNotIn("reavaliacao", parcial["resultados"][alfa])
        self.rodar_ok(cenario, "gate", "--run-id", run_id)
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [alfa])
        resultado = gate_ck["resultados"][alfa]
        self.assertEqual(resultado["veredito"], "APROVADO")
        self.assertEqual(resultado["tentativa_anterior"]["nao_verificado"], ["NV_ERRO_REDE"])
        self.assertNotIn("tentativa_anterior", resultado["tentativa_anterior"])
        self.assertEqual(cenario.chamadas["gate:" + alfa], 3)
        self.rodar_ok(cenario, "tudo", "--run-id", run_id)
        self.assertEqual(cenario.chamadas["gate:" + alfa], 3)
        self.assert_verificacao_ok(run_id)

    def test_orcamento_goplus_zerado_nao_reavalia_e_registra_o_motivo(self):
        cenario = CenarioReavaliacao({0: [falha("NV_ERRO_REDE"), APROVADO]})
        alfa = cenario.chave(0)

        def zerar_goplus(_cliente, _contexto, orcamento):
            orcamento["goplus"] = 0

        cenario.gate_extra = zerar_goplus
        saida = self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [])
        self.assertEqual(gate_ck["recuperados"], [])
        self.assertEqual(gate_ck["nao_reavaliados"], {alfa: descobrir.MOTIVO_SEM_ORCAMENTO_GOPLUS})
        self.assertEqual(gate_ck["resultados"][alfa]["nao_verificado"], ["NV_ERRO_REDE"])
        self.assertNotIn("reavaliacao", gate_ck["resultados"][alfa])
        self.assert_chamadas_do_gate(cenario, run_id, {})
        registro = descobrir.registro_estagio(self.execucoes(), run_id, "gate")
        self.assertEqual((registro["contagens"]["reavaliados"], registro["contagens"]["recuperados"]), (0, 0))
        self.assertEqual(registro["orcamento_goplus_restante"], 0)
        self.assertIn("sem reavaliação por orçamento GoPlus esgotado: 1", saida)
        self.assert_verificacao_ok(run_id)


class TesteNaoReavaliaveis(BaseReavaliacao):
    def _rodar_sem_reavaliacao(self, primeiro_resultado: Any) -> Tuple[CenarioReavaliacao, str, Dict[str, Any]]:
        cenario = CenarioReavaliacao({0: [primeiro_resultado, APROVADO]})
        self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [])
        self.assertEqual(gate_ck["nao_reavaliados"], {})
        self.assert_chamadas_do_gate(cenario, run_id, {})
        self.assertNotIn("reavaliacao", gate_ck["resultados"][cenario.chave(0)])
        self.assert_verificacao_ok(run_id)
        return cenario, run_id, gate_ck["resultados"][cenario.chave(0)]

    def test_nv_de_rede_junto_com_nv_que_nao_e_de_rede_nao_e_reavaliado(self):
        _cenario, _run_id, resultado = self._rodar_sem_reavaliacao(falha("NV_ERRO_REDE", "NV_SOURCIFY"))
        self.assertEqual(resultado["nao_verificado"], ["NV_ERRO_REDE", "NV_SOURCIFY"])

    def test_token_vetado_nao_e_reavaliado(self):
        primeiro = {"veredito": "VETO", "vetos": ["G_HONEYPOT_SIMULADO"], "nao_verificado": ["NV_ERRO_REDE"]}
        _cenario, _run_id, resultado = self._rodar_sem_reavaliacao(primeiro)
        self.assertEqual(resultado["veredito"], "VETO")

    def test_erro_interno_nao_e_reavaliado(self):
        _cenario, _run_id, resultado = self._rodar_sem_reavaliacao(ValueError("falha sintética"))
        self.assertEqual(resultado["nao_verificado"], ["NV_ERRO_INTERNO"])


class TesteTokenPairsComFalhaDeRede(BaseReavaliacao):
    def test_falha_de_rede_no_token_pairs_e_reavaliada_com_pares_buscados_de_novo(self):
        tokens = tokens_padrao()
        erro = http_util.ErroHttp(None, url_token_pairs("arbitrum", tokens[0]["endereco"]), "falha de rede: URLError")
        cenario = CenarioReavaliacao({}, {0: [erro, None]})
        alfa = cenario.chave(0)
        saida = self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        resultado = gate_ck["resultados"][alfa]
        anterior = resultado["tentativa_anterior"]
        self.assertEqual(anterior["nao_verificado"], [descobrir.NV_LIQUIDEZ])
        self.assertIs(anterior["falha_de_rede_token_pairs"], True)
        self.assertEqual(anterior["erro"], "token-pairs sem resposta: HTTP None em api.dexscreener.com")
        self.assertEqual(
            anterior["erro_http"],
            {"tipo": "ErroHttp", "status": None, "detalhe": "HTTP None em api.dexscreener.com", "motivo": "falha de rede: URLError"},
        )
        self.assertEqual(resultado["veredito"], "APROVADO")
        self.assertEqual(cenario.chamadas["pares:" + alfa], 2)
        self.assertEqual(gate_ck["pares"][alfa]["estado"], "ok")
        self.assertEqual(gate_ck["reavaliados"], [alfa])
        self.assertEqual(gate_ck["recuperados"], [alfa])
        self.assert_chamadas_do_gate(cenario, run_id, {})
        contagens = self.contagens_gate(run_id)
        self.assertEqual((contagens["pares_completos"], contagens["pares_indisponiveis"]), (len(gate_ck["fila"]), 0))
        self.assertIn(f"## 1. {alfa}", saida)
        self.assert_verificacao_ok(run_id)

    def test_falha_de_token_pairs_que_nao_e_de_rede_nao_e_reavaliada(self):
        cenario = CenarioReavaliacao({}, {0: [ValueError("formato sintético"), None]})
        alfa = cenario.chave(0)
        self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        resultado = gate_ck["resultados"][alfa]
        self.assertEqual(resultado["nao_verificado"], [descobrir.NV_LIQUIDEZ])
        self.assertNotIn("falha_de_rede_token_pairs", resultado)
        self.assertNotIn("erro_http", resultado)
        self.assertEqual(gate_ck["reavaliados"], [])
        self.assertEqual(cenario.chamadas["pares:" + alfa], 1)
        self.assert_verificacao_ok(run_id)


class TesteVerificarFunilNaReavaliacao(BaseReavaliacao):
    def run_com_reavaliacao(self) -> Tuple[str, str, str]:
        cenario = CenarioReavaliacao({0: [falha("NV_ERRO_REDE"), APROVADO], 4: [falha("NV_HOST_PARADO"), falha("NV_HOST_PARADO")]})
        self.rodar_ok(cenario, "tudo")
        return self.ultima_run(), cenario.chave(0), cenario.chave(4)

    def verificar_adulterado(self, run_id: str, alterar: Callable[[Dict[str, Any]], None]) -> Tuple[bool, List[str]]:
        original = self.gate_ck(run_id)
        adulterado = json.loads(json.dumps(original))
        alterar(adulterado)
        descobrir.gravar_checkpoint(run_id, "gate.json", adulterado)
        try:
            return verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())
        finally:
            descobrir.gravar_checkpoint(run_id, "gate.json", original)

    def test_checkpoint_integro_com_reavaliados_passa(self):
        run_id, alfa, epsilon = self.run_com_reavaliacao()
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [alfa, epsilon])
        self.assertEqual(gate_ck["recuperados"], [alfa])
        self.assert_verificacao_ok(run_id)

    def test_checkpoints_adulterados_sao_recusados(self):
        run_id, alfa, epsilon = self.run_com_reavaliacao()

        def fora_da_fila(gate_ck):
            gate_ck["reavaliados"].append(CHAVE_FORA_DA_FILA)

        def duas_vezes(gate_ck):
            gate_ck["reavaliados"].append(alfa)

        def duas_tentativas(gate_ck):
            anterior = gate_ck["resultados"][alfa]["tentativa_anterior"]
            anterior["tentativa_anterior"] = dict(anterior)

        def anterior_com_outro_nv(gate_ck):
            gate_ck["resultados"][alfa]["tentativa_anterior"]["nao_verificado"] = ["NV_ERRO_REDE", "NV_SOURCIFY"]
            gate_ck["resultados"][alfa]["reavaliacao"]["motivos_anteriores"] = ["NV_ERRO_REDE", "NV_SOURCIFY"]

        def anterior_vetado(gate_ck):
            anterior = gate_ck["resultados"][alfa]["tentativa_anterior"]
            anterior["veredito"] = "VETO"
            anterior["vetos"] = ["G_HONEYPOT_SIMULADO"]

        def anterior_de_outro_token(gate_ck):
            resultado_epsilon = gate_ck["resultados"][epsilon]
            gate_ck["resultados"][alfa]["tentativa_anterior"] = dict(resultado_epsilon["tentativa_anterior"])
            gate_ck["resultados"][alfa]["reavaliacao"]["motivos_anteriores"] = list(resultado_epsilon["reavaliacao"]["motivos_anteriores"])

        def sem_tentativa(gate_ck):
            del gate_ck["resultados"][alfa]["tentativa_anterior"]

        def sem_bloco(gate_ck):
            del gate_ck["resultados"][alfa]["reavaliacao"]

        def motivos_trocados(gate_ck):
            gate_ck["resultados"][alfa]["reavaliacao"]["motivos_anteriores"] = ["NV_GOPLUS_LIMITE"]

        def fora_da_lista(gate_ck):
            gate_ck["reavaliados"].remove(alfa)
            gate_ck["recuperados"].remove(alfa)

        def recuperado_inventado(gate_ck):
            gate_ck["recuperados"].append(epsilon)

        def contagem_divergente(gate_ck):
            gate_ck["reavaliados"].remove(epsilon)
            del gate_ck["resultados"][epsilon]["tentativa_anterior"]
            del gate_ck["resultados"][epsilon]["reavaliacao"]

        def listas_removidas(gate_ck):
            del gate_ck["reavaliados"]
            del gate_ck["recuperados"]

        casos = [
            (fora_da_fila, "reavaliado fora da fila do gate"),
            (duas_vezes, "token reavaliado mais de uma vez"),
            (duas_tentativas, "mais de uma tentativa anterior"),
            (anterior_com_outro_nv, "não era NAO_VERIFICADO reavaliável"),
            (anterior_vetado, "não era NAO_VERIFICADO reavaliável"),
            (anterior_de_outro_token, "não era NAO_VERIFICADO reavaliável"),
            (sem_tentativa, "sem a tentativa anterior"),
            (sem_bloco, "sem o bloco de reavaliação"),
            (motivos_trocados, "motivos anteriores diferentes"),
            (fora_da_lista, "fora da lista de reavaliados"),
            (recuperado_inventado, "recuperados do gate.json não conferem"),
            (contagem_divergente, "contagens de reavaliação do gate"),
            (listas_removidas, "reavaliados ou recuperados ausentes ou fora do formato"),
        ]
        self.assert_recusados(run_id, casos)

    def assert_recusados(self, run_id: str, casos: List[Tuple[Callable[[Dict[str, Any]], None], str]]) -> None:
        for alterar, trecho in casos:
            with self.subTest(adulteracao=alterar.__name__):
                ok, erros = self.verificar_adulterado(run_id, alterar)
                self.assertFalse(ok)
                self.assertTrue(any(trecho in erro for erro in erros), erros)
        self.assert_verificacao_ok(run_id)

    def test_adulteracoes_que_mantem_as_contagens_sao_recusadas_pela_linha_encadeada(self):
        run_id, alfa, epsilon = self.run_com_reavaliacao()
        beta, delta = self.gate_ck(run_id)["top_k"][1], self.gate_ck(run_id)["top_k"][3]

        def trocar_quem_recuperou(gate_ck):
            resultados = gate_ck["resultados"]
            novo_alfa = dict(
                resultados[epsilon],
                asset_key=alfa,
                tentativa_anterior=resultados[alfa]["tentativa_anterior"],
                reavaliacao=dict(resultados[alfa]["reavaliacao"], recuperado=False),
            )
            novo_epsilon = dict(
                resultados[alfa],
                asset_key=epsilon,
                tentativa_anterior=resultados[epsilon]["tentativa_anterior"],
                reavaliacao=dict(resultados[epsilon]["reavaliacao"], recuperado=True),
            )
            resultados[alfa], resultados[epsilon] = novo_alfa, novo_epsilon
            gate_ck["recuperados"] = [epsilon]

        def trocar_vereditos_sem_reavaliacao(gate_ck):
            resultados = gate_ck["resultados"]
            resultados[beta], resultados[delta] = dict(resultados[delta], asset_key=beta), dict(resultados[beta], asset_key=delta)

        def resultado_fora_da_fila(gate_ck):
            gate_ck["resultados"][CHAVE_FORA_DA_FILA] = dict(APROVADO, asset_key=CHAVE_FORA_DA_FILA)

        self.assertEqual(self.gate_ck(run_id)["resultados"][beta]["veredito"], "VETO")
        self.assertEqual(self.gate_ck(run_id)["resultados"][delta]["veredito"], "APROVADO")
        casos = [
            (trocar_quem_recuperou, "diferente do gate encadeado em candidatos.jsonl"),
            (trocar_vereditos_sem_reavaliacao, "diferente do gate encadeado em candidatos.jsonl"),
            (resultado_fora_da_fila, "diferente do gate encadeado em candidatos.jsonl"),
        ]
        self.assert_recusados(run_id, casos)
        ok, erros = self.verificar_adulterado(run_id, trocar_vereditos_sem_reavaliacao)
        self.assertTrue(any(beta in erro and delta in erro for erro in erros), erros)

    def test_bloco_de_reavaliacao_e_nao_reavaliados_coerentes_com_os_resultados(self):
        run_id, alfa, epsilon = self.run_com_reavaliacao()

        def recuperado_mentiroso(gate_ck):
            gate_ck["resultados"][epsilon]["reavaliacao"]["recuperado"] = True

        def recuperado_negado(gate_ck):
            gate_ck["resultados"][alfa]["reavaliacao"]["recuperado"] = False

        def nao_reavaliado_fora_da_fila(gate_ck):
            gate_ck["nao_reavaliados"] = {CHAVE_FORA_DA_FILA: descobrir.MOTIVO_SEM_ORCAMENTO_GOPLUS}

        def nao_reavaliado_ja_reavaliado(gate_ck):
            gate_ck["nao_reavaliados"] = {epsilon: descobrir.MOTIVO_SEM_ORCAMENTO_GOPLUS}

        def nao_reavaliados_fora_do_formato(gate_ck):
            gate_ck["nao_reavaliados"] = [epsilon]

        casos = [
            (recuperado_mentiroso, "reavaliacao.recuperado diferente do resultado"),
            (recuperado_negado, "reavaliacao.recuperado diferente do resultado"),
            (nao_reavaliado_fora_da_fila, "não reavaliado fora da fila do gate"),
            (nao_reavaliado_ja_reavaliado, "em reavaliados e em nao_reavaliados"),
            (nao_reavaliados_fora_do_formato, "nao_reavaliados ausente ou fora do formato"),
        ]
        self.assert_recusados(run_id, casos)

    def test_nao_reavaliados_por_orcamento_goplus_conferidos_contra_os_resultados(self):
        cenario = CenarioReavaliacao({0: [falha("NV_ERRO_REDE"), APROVADO]})
        alfa, beta = cenario.chave(0), cenario.chave(1)

        def zerar_goplus(_cliente, _contexto, orcamento):
            orcamento["goplus"] = 0

        cenario.gate_extra = zerar_goplus
        self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        self.assertEqual(self.gate_ck(run_id)["nao_reavaliados"], {alfa: descobrir.MOTIVO_SEM_ORCAMENTO_GOPLUS})

        def motivo_nao_textual(gate_ck):
            gate_ck["nao_reavaliados"][alfa] = 123

        def motivo_vazio(gate_ck):
            gate_ck["nao_reavaliados"][alfa] = "  "

        def nv_de_rede_esquecido(gate_ck):
            gate_ck["nao_reavaliados"] = {}

        def nao_reavaliado_sem_nv_de_rede(gate_ck):
            gate_ck["nao_reavaliados"][beta] = descobrir.MOTIVO_SEM_ORCAMENTO_GOPLUS

        casos = [
            (motivo_nao_textual, "sem motivo em texto"),
            (motivo_vazio, "sem motivo em texto"),
            (nv_de_rede_esquecido, "sem reavaliação e sem motivo em nao_reavaliados"),
            (nao_reavaliado_sem_nv_de_rede, "sem resultado NAO_VERIFICADO reavaliável"),
        ]
        self.assert_recusados(run_id, casos)

    def test_contagens_do_registro_conferem_com_o_gate_json_antes_do_exibir(self):
        cenario = CenarioReavaliacao({0: [falha("NV_ERRO_REDE"), APROVADO]})
        run_id = self.preparar_ate_sinal(cenario)
        self.rodar_ok(cenario, "gate", "--run-id", run_id)
        self.assertEqual(self.candidatos(run_id), [])
        beta = cenario.chave(1)
        self.assertEqual(self.gate_ck(run_id)["resultados"][beta]["veredito"], "VETO")

        def veto_virou_aprovado(gate_ck):
            gate_ck["resultados"][beta] = dict(gate_ck["resultados"][beta], veredito="APROVADO", vetos=[])

        self.assert_recusados(run_id, [(veto_virou_aprovado, "contagens do registro do gate diferentes do gate.json")])
        ok, erros = self.verificar_adulterado(run_id, veto_virou_aprovado)
        self.assertTrue(any("aprovados_top" in erro and "vetos_top" in erro for erro in erros), erros)

    def test_run_antiga_sem_campos_de_reavaliacao_continua_verificavel(self):
        original = descobrir.FUNCOES_ESTAGIO["gate"]

        def gate_sem_reavaliacao(sessao, estado):
            resultado = original(sessao, estado)
            for campo in ("reavaliados", "recuperados"):
                resultado["contagens"].pop(campo)
            for campo in ("reavaliados", "recuperados", "nao_reavaliados"):
                resultado["checkpoint"].pop(campo)
            return resultado

        cenario = CenarioReavaliacao({})
        with mock.patch.dict(descobrir.FUNCOES_ESTAGIO, {"gate": gate_sem_reavaliacao}):
            saida = self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        self.assertNotIn("reavaliados", self.gate_ck(run_id))
        self.assertNotIn("reavaliados", self.contagens_gate(run_id))
        self.assertIn("reavaliados por falha transitória: 0, recuperados: 0", saida)
        self.assert_verificacao_ok(run_id)
        alfa = cenario.chave(0)

        def marca_sem_lista(gate_ck):
            gate_ck["resultados"][alfa]["tentativa_anterior"] = falha("NV_ERRO_REDE")

        ok, erros = self.verificar_adulterado(run_id, marca_sem_lista)
        self.assertFalse(ok)
        self.assertTrue(any("sem lista de reavaliados" in erro for erro in erros), erros)


if __name__ == "__main__":
    unittest.main()
