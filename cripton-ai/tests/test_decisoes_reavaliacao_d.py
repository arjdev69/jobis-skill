from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from unittest import mock

from apoio import CasoComDados
from test_decisoes_integracao_c import GOPLUS, ClienteQueEsgotaOPrazoNaReavaliacao, trocar_goplus
from test_decisoes_integracao_c import limites_seguidos as limites_seguidos_no_goplus
from test_decisoes_reavaliacao import APROVADO, BaseReavaliacao, CenarioReavaliacao, falha
from test_decisoes_reavaliacao_c import APROVADO_COM_CHAVE, CORPO_RPC, GOPLUS_CODE_2, RPC_ETHEREUM, CenarioComParada, hostname, limites_seguidos, transitoria
from test_descobrir import BaseDescoberta, Relogio, manifesto_ponta_a_ponta, sinal_rank_correto

import comum
import descobrir
import http_util
import linguagem
import protocolo as protocolo_descoberta
import verificar_funil

URL_DEX = "https://api.dexscreener.com/tokens/v1/base/0x" + "ab" * 20
MOTIVO_RPC_ETHEREUM = "host parado no processo: ethereum-rpc.publicnode.com"


class ClienteOnlineComRoteiro(http_util.Cliente):
    def __init__(self, fixtures: Path):
        super().__init__(offline=False, usar_cache=True, dormir=lambda _segundos: None, hosts_permitidos=http_util.HOSTS_DESCOBERTA)
        self._roteiro = http_util._Fixtures(fixtures)
        self.chamadas_de_rede: List[Tuple[str, str]] = []

    def _executar_rede(self, metodo: str, url: str, corpo: Any, timeout: float) -> Tuple[int, bytes]:
        self.chamadas_de_rede.append((metodo, url))
        return self._roteiro.responder(metodo, url, corpo)

    def gets_no_goplus(self) -> int:
        return sum(1 for metodo, url in self.chamadas_de_rede if metodo == "GET" and hostname(url) == GOPLUS)


def code_transitorio_e_depois_completo(code: int) -> Callable[[Any], List[Dict[str, Any]]]:
    def passos(dados: Any) -> List[Dict[str, Any]]:
        return [{"status": 200, "dados": {"code": code, "message": "resposta parcial sintetica", "result": {}}}, {"status": 200, "dados": dados}]

    return passos


def resultado_nv_derivado_de_rede() -> Dict[str, Any]:
    return {
        "asset_key": "base:0x" + "ab" * 20,
        "modo": "descobrir",
        "veredito": "NAO_VERIFICADO",
        "vetos": [],
        "nao_verificado": ["NV_SOURCIFY", "NV_ERRO_REDE"],
        "nv_transitorios": {"NV_SOURCIFY": "goplus_sem_resposta"},
        "rotulos": ["sinal_nao_prova"],
        "requer_explicacao": [],
        "etapas": {},
        "chamadas": {},
        "observed_at": "2026-12-07T11:59:00Z",
    }


def membro_com_liquidez(liquidez_usd: float) -> Dict[str, Any]:
    return {
        "asset_key": "base:0x" + "ab" * 20,
        "liquidez_soma_usd": comum.valor(liquidez_usd, URL_DEX, "2026-12-07T11:58:00Z"),
        "fontes": {"dexscreener": {"source_url": URL_DEX, "observed_at": "2026-12-07T11:58:00Z"}},
        "observed_at": "2026-12-07T11:58:00Z",
    }


class TesteDrenagemDeixaVetoSemTransitorios(CasoComDados):
    def setUp(self) -> None:
        super().setUp()
        self.protocolo = protocolo_descoberta.carregar()[0]
        self.fotos = [{"data": "2026-12-05T12:00:00Z", "liquidez_usd": 1_000_000.0}]

    def test_veto_de_drenagem_esvazia_nv_transitorios(self):
        complementado = descobrir.complementar_drenagem(resultado_nv_derivado_de_rede(), membro_com_liquidez(100.0), self.fotos, [], self.protocolo)
        self.assertEqual(complementado["veredito"], "VETO")
        self.assertEqual(complementado["vetos"], [descobrir.G_DRENAGEM])
        self.assertEqual(complementado["nv_transitorios"], {})
        self.assertIs(descobrir.nv_reavaliavel(complementado), False)

    def test_sem_drenagem_os_transitorios_do_gate_continuam(self):
        complementado = descobrir.complementar_drenagem(resultado_nv_derivado_de_rede(), membro_com_liquidez(990_000.0), self.fotos, [], self.protocolo)
        self.assertEqual(complementado["veredito"], "NAO_VERIFICADO")
        self.assertEqual(complementado["nv_transitorios"], {"NV_SOURCIFY": "goplus_sem_resposta"})
        self.assertIs(descobrir.nv_reavaliavel(complementado), True)


class BaseGateReal(BaseDescoberta):
    def setUp(self) -> None:
        super().setUp()
        self.protocolo = protocolo_descoberta.carregar()[0]

    def manifesto(self, ajustar: Callable[[List[Dict[str, Any]]], List[Dict[str, Any]]] = lambda respostas: respostas) -> Path:
        return self.criar_fixtures(ajustar(manifesto_ponta_a_ponta(self.protocolo)))

    def rodar_real(self, fixtures: Path, *argv: str, cliente: Optional[Callable[[], Any]] = None, relogio: Any = None) -> Tuple[int, str]:
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = descobrir.main([*argv, "--offline", "--fixtures", str(fixtures)], fabrica_cliente=cliente, relogio=relogio)
        return codigo, saida.getvalue()

    def gate_ck(self, run_id: str) -> Dict[str, Any]:
        return descobrir.ler_checkpoint(run_id, "gate.json")

    def fabrica_online(self, fixtures: Path) -> Tuple[Callable[[], ClienteOnlineComRoteiro], List[ClienteOnlineComRoteiro]]:
        criados: List[ClienteOnlineComRoteiro] = []

        def fabrica() -> ClienteOnlineComRoteiro:
            criados.append(ClienteOnlineComRoteiro(fixtures))
            return criados[-1]

        return fabrica, criados


class TesteCodigoTransitorioDoGoplusNaoVemDoCache(BaseGateReal):
    def test_reavaliacao_consulta_o_goplus_de_novo_com_o_cache_do_dia_ligado(self):
        for code, origem in ((2, "goplus_code_2"), (5000, "goplus_code_5000")):
            with self.subTest(code=code):
                self.isolar_dados_em_pasta_exclusiva()
                fixtures = self.manifesto(lambda respostas: trocar_goplus(respostas, code_transitorio_e_depois_completo(code)))
                fabrica, criados = self.fabrica_online(fixtures)
                codigo, saida = self.rodar_real(fixtures, "tudo", cliente=fabrica)
                self.assertEqual(codigo, 0, saida)
                run_id = self.ultima_run()
                gate_ck = self.gate_ck(run_id)
                fila = gate_ck["fila"]
                self.assertEqual(len(fila), 2)
                self.assertEqual(gate_ck["reavaliados"], fila)
                self.assertEqual(gate_ck["recuperados"], fila)
                for chave in fila:
                    resultado = gate_ck["resultados"][chave]
                    self.assertEqual(resultado["veredito"], "APROVADO", resultado["nao_verificado"])
                    self.assertEqual(resultado["tentativa_anterior"]["nv_transitorios"], {"NV_GOPLUS_CODIGO": origem})
                self.assertEqual(len(criados), 1)
                self.assertEqual(criados[0].gets_no_goplus(), 4)
                self.assertIn("reavaliados por falha transitória: 2, recuperados: 2", saida)
                self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
                ok, erros = verificar_funil.verificar(run_id)
                self.assertTrue(ok, erros)

    def test_retomada_em_processo_novo_nao_le_o_code_transitorio_do_cache(self):
        respostas_ok = self.manifesto()
        for estagio in ("coletar", "universo", "sinal"):
            codigo, saida = self.rodar_real(respostas_ok, estagio)
            self.assertEqual(codigo, 0, saida)
        run_id = self.ultima_run()
        com_code_2 = self.manifesto(lambda respostas: trocar_goplus(respostas, code_transitorio_e_depois_completo(2)))
        relogio = Relogio()
        fabrica_code_2, _criados = self.fabrica_online(com_code_2)
        codigo, saida = self.rodar_real(
            com_code_2, "gate", "--run-id", run_id, cliente=lambda: ClienteQueEsgotaOPrazoNaReavaliacao(fabrica_code_2(), relogio), relogio=relogio
        )
        self.assertEqual(codigo, 3, saida)
        parcial = descobrir.ler_checkpoint(run_id, "gate.parcial.json")
        primeiro, segundo = list(parcial["resultados"])
        self.assertEqual(parcial["reavaliados"], [primeiro])
        self.assertEqual(parcial["resultados"][primeiro]["veredito"], "APROVADO")
        self.assertEqual(parcial["resultados"][segundo]["nao_verificado"], ["NV_GOPLUS_CODIGO"])
        fabrica_ok, criados_ok = self.fabrica_online(respostas_ok)
        codigo, saida = self.rodar_real(respostas_ok, "gate", "--run-id", run_id, cliente=fabrica_ok)
        self.assertEqual(codigo, 0, saida)
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [primeiro, segundo])
        self.assertEqual(gate_ck["recuperados"], [primeiro, segundo])
        self.assertEqual(gate_ck["resultados"][segundo]["veredito"], "APROVADO", gate_ck["resultados"][segundo]["nao_verificado"])
        self.assertEqual(gate_ck["resultados"][segundo]["tentativa_anterior"]["nv_transitorios"], GOPLUS_CODE_2)
        self.assertEqual(criados_ok[0].gets_no_goplus(), 1)


class TesteVerificarFunilConfereHostParadoNoReavaliado(BaseGateReal):
    def test_reavaliado_com_host_consultado_ja_parado_e_recusado(self):
        fixtures = self.manifesto(lambda respostas: trocar_goplus(respostas, limites_seguidos_no_goplus))
        with mock.patch.object(descobrir, "hosts_parados_para_o_token", return_value=[]):
            codigo, saida = self.rodar_real(fixtures, "tudo")
        self.assertEqual(codigo, descobrir.CODIGO_FALHA, saida)
        self.assertIn("verificar_funil falhou", saida)
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], gate_ck["fila"])
        for chave in gate_ck["reavaliados"]:
            self.assertEqual(gate_ck["resultados"][chave]["reavaliacao"]["hosts_parados_no_processo"], [GOPLUS])
        ok, erros = verificar_funil.verificar(run_id)
        self.assertFalse(ok)
        for chave in gate_ck["reavaliados"]:
            esperado = f"reavaliado {chave} com host parado que o gate consulta para o token: {GOPLUS}"
            self.assertTrue(any(esperado in erro for erro in erros), erros)
            self.assertIn(esperado, saida)


class BaseAdulteracao(BaseReavaliacao):
    def verificar_adulterado(self, run_id: str, alterar: Callable[[Dict[str, Any]], None]) -> Tuple[bool, List[str]]:
        original = self.gate_ck(run_id)
        adulterado = json.loads(json.dumps(original))
        alterar(adulterado)
        descobrir.gravar_checkpoint(run_id, "gate.json", adulterado)
        try:
            return verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())
        finally:
            descobrir.gravar_checkpoint(run_id, "gate.json", original)

    def assert_recusado(self, run_id: str, alterar: Callable[[Dict[str, Any]], None], trecho: str) -> None:
        ok, erros = self.verificar_adulterado(run_id, alterar)
        self.assertFalse(ok)
        self.assertTrue(any(trecho in erro for erro in erros), erros)

    def assert_aceito(self, run_id: str, alterar: Callable[[Dict[str, Any]], None]) -> None:
        ok, erros = self.verificar_adulterado(run_id, alterar)
        self.assertTrue(ok, erros)


class TesteVerificarFunilConfereHostParadoComRegraAntiga(BaseReavaliacao):
    def test_run_antiga_sem_nv_transitorios_continua_verificavel_e_a_nova_nao(self):
        cenario = CenarioReavaliacao({0: [falha("NV_ERRO_REDE"), APROVADO]})
        alfa = cenario.chave(0)
        self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        self.assert_verificacao_ok(run_id)
        registro_gate = descobrir.registro_estagio(self.execucoes(), run_id, "gate")
        gate_ck = self.gate_ck(run_id)
        self.assertFalse(any("nv_transitorios" in resultado for resultado in gate_ck["resultados"].values()))
        gate_ck["resultados"][alfa]["reavaliacao"]["hosts_parados_no_processo"] = [GOPLUS]
        self.assertEqual(verificar_funil.verificar_reavaliacao("", registro_gate, gate_ck), [])
        gate_ck["resultados"][alfa]["nv_transitorios"] = {}
        self.assertEqual(
            verificar_funil.verificar_reavaliacao("", registro_gate, gate_ck),
            [f"reavaliado {alfa} com host parado que o gate consulta para o token: {GOPLUS}"],
        )


class TesteVerificarFunilConfereMotivosDosNaoReavaliados(BaseAdulteracao):
    def run_com_host_parado(self) -> Tuple[str, str, str]:
        fixtures = self.criar_fixtures([limites_seguidos(RPC_ETHEREUM, "POST", CORPO_RPC)])
        cenario = CenarioComParada({0: [falha("NV_ERRO_REDE"), APROVADO_COM_CHAVE]}, paradas_no_gate={2: ("POST", RPC_ETHEREUM)})
        codigo, saida = self.rodar(cenario, "tudo", fixtures=fixtures)
        self.assertEqual(codigo, 0, saida)
        run_id = self.ultima_run()
        gama = cenario.chave(2)
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["nao_reavaliados"], {gama: MOTIVO_RPC_ETHEREUM})
        self.assertEqual(gate_ck["orcamento_restante"]["goplus"], 25)
        self.assert_verificacao_ok(run_id)
        return run_id, gama, cenario.chave(0)

    def test_motivo_fora_dos_previstos_e_recusado(self):
        run_id, gama, _alfa = self.run_com_host_parado()
        for motivo in ("decidi não reavaliar", "orçamento GoPlus esgotado", "host parado"):
            with self.subTest(motivo=motivo):
                self.assert_recusado(
                    run_id,
                    lambda gate_ck, motivo=motivo: gate_ck["nao_reavaliados"].__setitem__(gama, motivo),
                    f"não reavaliado {gama} com motivo fora dos previstos",
                )

    def test_motivo_de_orcamento_goplus_esgotado_exige_orcamento_esgotado(self):
        run_id, gama, _alfa = self.run_com_host_parado()

        def orcamento_esgotado_com_orcamento_sobrando(gate_ck):
            gate_ck["nao_reavaliados"][gama] = descobrir.MOTIVO_SEM_ORCAMENTO_GOPLUS

        def orcamento_esgotado_com_orcamento_zerado(gate_ck):
            orcamento_esgotado_com_orcamento_sobrando(gate_ck)
            gate_ck["orcamento_restante"]["goplus"] = 0

        def orcamento_esgotado_sem_orcamento_registrado(gate_ck):
            orcamento_esgotado_com_orcamento_sobrando(gate_ck)
            gate_ck["orcamento_restante"] = {}

        self.assert_recusado(run_id, orcamento_esgotado_com_orcamento_sobrando, f"não reavaliado {gama} por orçamento GoPlus esgotado com orçamento restante de 25")
        self.assert_aceito(run_id, orcamento_esgotado_com_orcamento_zerado)
        self.assert_aceito(run_id, orcamento_esgotado_sem_orcamento_registrado)


class TesteOrcamentoEsgotadoNaoApagaMotivoDeHostParado(BaseReavaliacao):
    def test_host_parado_antes_e_orcamento_esgotado_depois_mantem_os_dois_motivos(self):
        fixtures = self.criar_fixtures([limites_seguidos(RPC_ETHEREUM, "POST", CORPO_RPC)])
        cenario = CenarioComParada(
            {
                3: [falha("NV_ERRO_REDE"), APROVADO_COM_CHAVE],
                4: [transitoria(GOPLUS_CODE_2), APROVADO_COM_CHAVE],
                5: [falha("NV_GOPLUS_LIMITE"), APROVADO_COM_CHAVE],
            },
            paradas_no_gate={2: ("POST", RPC_ETHEREUM)},
        )
        parar = cenario.gate_extra

        def zerar_goplus_na_primeira_reavaliacao(cliente, contexto, orcamento):
            if cenario.chamadas["gate:" + contexto["asset_key"]] == 2:
                orcamento["goplus"] = 0
            parar(cliente, contexto, orcamento)

        cenario.gate_extra = zerar_goplus_na_primeira_reavaliacao
        gama, delta, epsilon, zeta = (cenario.chave(indice) for indice in (2, 3, 4, 5))
        codigo, saida = self.rodar(cenario, "tudo", fixtures=fixtures)
        self.assertEqual(codigo, 0, saida)
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        self.assertLess(gate_ck["fila"].index(gama), gate_ck["fila"].index(delta))
        self.assertEqual(gate_ck["reavaliados"], [delta])
        self.assertEqual(
            gate_ck["nao_reavaliados"],
            {gama: MOTIVO_RPC_ETHEREUM, epsilon: descobrir.MOTIVO_SEM_ORCAMENTO_GOPLUS, zeta: descobrir.MOTIVO_SEM_ORCAMENTO_GOPLUS},
        )
        self.assertIn("sem reavaliação por orçamento GoPlus esgotado: 2, sem reavaliação por host parado no processo: 1)", saida)
        resumo = comum.ler_json(descobrir.caminho_run(run_id, "resumo_llm.json"))
        self.assertEqual((resumo["funil"]["sem_reavaliacao_orcamento_goplus"], resumo["funil"]["sem_reavaliacao_host_parado"]), (2, 1))
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
        self.assert_verificacao_ok(run_id)
