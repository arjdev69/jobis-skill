from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from test_decisoes_gate_c import CasoGateC, cenario_lp, cenario_sem, destravada, sourcify_nao_verificado, url_goplus, url_honeypot, url_sourcify
from test_descobrir import BaseDescoberta, Relogio, manifesto_ponta_a_ponta
from test_gate import ENDERECO_PAR, ENDERECO_TOKEN, PROTOCOLO, Cenario, ClienteRegistrador, par_dex

import comum
import descobrir
import gate
import http_util
import linguagem
import protocolo as protocolo_descoberta
import verificar_funil

GOPLUS = "api.gopluslabs.io"
MOTIVO_GOPLUS_PARADO = "host parado no processo: api.gopluslabs.io"
PRAZO_ESGOTADO_S = 10_000.0
SOURCIFY_POR_REDE = {gate.NV_SOURCIFY: "sourcify_sem_resposta_por_rede"}
SOURCIFY_POR_GOPLUS = {gate.NV_SOURCIFY: "goplus_sem_resposta"}
CAMPOS_NULOS_POR_HONEYPOT = {gate.NV_GOPLUS_CAMPOS_NULOS: "honeypot_sem_resposta_por_rede"}
REFERENCIA_DESCOBERTA = Path(__file__).resolve().parent.parent / "references" / "descoberta.md"
POEIRA_DA_REFERENCIA = "0.0003"
TOTAL_EM_QUE_O_TETO_DA_POEIRA_CHEGA_A_99 = 3300
GENERALIZACAO_ERRADA_DA_POEIRA = "Poeira destravada sozinha numa lista com mais holders fica com teto abaixo de 99"


def como_gravado_no_estagio(cenario: Cenario, resultado: Dict[str, Any]) -> Dict[str, Any]:
    chave = comum.asset_key(cenario.rede, cenario.endereco)
    normalizado = descobrir.normalizar_resultado_gate(chave, resultado)
    complementado = descobrir.complementar_drenagem(normalizado, cenario.membro(), [], [], PROTOCOLO)
    return json.loads(json.dumps(complementado))


class TesteContratoEntreGateEDescobrir(unittest.TestCase):
    def test_origens_e_codigos_de_rede_iguais_nos_dois_lados(self):
        origens_do_gate = {
            gate.NV_SOURCIFY: frozenset({gate.ORIGEM_SOURCIFY_SEM_RESPOSTA_POR_REDE, gate.ORIGEM_GOPLUS_SEM_RESPOSTA}),
            gate.NV_GOPLUS_CAMPOS_NULOS: frozenset({gate.ORIGEM_HONEYPOT_SEM_RESPOSTA_POR_REDE}),
            gate.NV_GOPLUS_CODIGO: frozenset(gate.ORIGEM_POR_CODE_GOPLUS.values()),
        }
        self.assertEqual(descobrir.ORIGENS_NV_TRANSITORIO, origens_do_gate)
        self.assertEqual(set(gate.ORIGEM_POR_CODE_GOPLUS), {2, 5000})
        self.assertEqual(descobrir.NV_DE_REDE, gate.NV_DE_FALHA_DE_REDE)
        self.assertEqual(descobrir.NV_LIQUIDEZ, gate.NV_LIQUIDEZ)
        self.assertTrue(set(descobrir.ORIGENS_NV_TRANSITORIO).isdisjoint(descobrir.NV_DE_REDE))
        textos = [codigo for codigo in origens_do_gate] + [origem for origens in origens_do_gate.values() for origem in origens]
        self.assertEqual(linguagem.ocorrencias_proibidas("\n".join(textos)), [])


class TesteGateRealNoPredicadoDaReavaliacao(CasoGateC):
    def assert_reavaliavel(self, cenario: Cenario, resultado: Dict[str, Any], nao_verificado: List[str], transitorios: Dict[str, str]) -> None:
        self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO, resultado["vetos"])
        self.assertEqual(sorted(resultado["nao_verificado"]), sorted(nao_verificado))
        self.assertEqual(resultado["nv_transitorios"], transitorios)
        gravado = como_gravado_no_estagio(cenario, resultado)
        self.assertEqual(descobrir.nv_transitorios_de(gravado), transitorios)
        self.assertEqual(descobrir.codigos_transitorios(gravado), frozenset(transitorios))
        self.assertIs(descobrir.nv_reavaliavel(gravado), True)
        self.assertIs(descobrir.tem_falha_de_rede(gravado), True)
        self.assertIs(descobrir.reavaliacao_recuperou(gravado), False)

    def assert_nao_reavaliavel(self, cenario: Cenario, resultado: Dict[str, Any], falha_de_rede: bool) -> None:
        self.assertEqual(resultado["nv_transitorios"], {})
        gravado = como_gravado_no_estagio(cenario, resultado)
        self.assertIs(descobrir.nv_reavaliavel(gravado), False)
        self.assertIs(descobrir.tem_falha_de_rede(gravado), falha_de_rede)

    def assert_recupera_com_veredito(self, cenario: Cenario, resultado: Dict[str, Any]) -> Dict[str, Any]:
        gravado = como_gravado_no_estagio(cenario, resultado)
        self.assertEqual(gravado["veredito"], gate.VEREDITO_APROVADO, gravado["vetos"] + gravado["nao_verificado"])
        self.assertEqual(gravado["nv_transitorios"], {})
        self.assertIs(descobrir.nv_reavaliavel(gravado), False)
        self.assertIs(descobrir.tem_falha_de_rede(gravado), False)
        self.assertIs(descobrir.reavaliacao_recuperou(gravado), True)
        return gravado

    def test_g3c_sourcify_sem_resposta_por_rede_e_reavaliavel_e_recupera(self):
        for status in (503, 429):
            with self.subTest(status=status):
                cenario = Cenario()
                cenario.goplus["is_open_source"] = "0"
                primeira = self.rodar_com_status(cenario, {url_sourcify(cenario): status})
                self.assert_reavaliavel(cenario, primeira, [gate.NV_SOURCIFY], SOURCIFY_POR_REDE)
                segunda = self.assert_recupera_com_veredito(cenario, self.rodar(cenario))
                self.assertIn(segunda["etapas"]["G5"]["brutos"]["match"], gate.MATCHES_SOURCIFY_VALIDOS)

    def test_g3c_goplus_sem_resposta_e_reavaliavel_e_recupera_pela_prova_do_goplus(self):
        for forma in ("404", "match nulo"):
            for status, codigo_de_rede in ((503, gate.NV_ERRO_REDE), (429, gate.NV_GOPLUS_LIMITE)):
                with self.subTest(forma=forma, status=status):
                    cenario = Cenario()
                    sourcify_nao_verificado(cenario, forma)
                    primeira = self.rodar_com_status(cenario, {url_goplus(cenario): status})
                    self.assert_reavaliavel(cenario, primeira, [gate.NV_SOURCIFY, codigo_de_rede], SOURCIFY_POR_GOPLUS)
                    segunda = self.assert_recupera_com_veredito(cenario, self.rodar(cenario))
                    self.assertEqual(segunda["etapas"]["G5"]["brutos"]["prova_codigo"], "goplus is_open_source")

    def test_g3c_honeypot_sem_resposta_por_rede_e_reavaliavel_e_recupera(self):
        for campos in (("cannot_sell_all",), ("buy_tax", "sell_tax")):
            for status, codigo_de_rede in ((502, gate.NV_ERRO_REDE), (429, gate.NV_HOST_PARADO)):
                with self.subTest(campos=campos, status=status):
                    cenario = cenario_sem(*campos)
                    primeira = self.rodar_com_status(cenario, {url_honeypot(cenario): status})
                    self.assertEqual(sorted(primeira["etapas"]["G3"]["brutos"]["campos_nulos"]), sorted(campos))
                    self.assert_reavaliavel(cenario, primeira, [codigo_de_rede, gate.NV_GOPLUS_CAMPOS_NULOS], CAMPOS_NULOS_POR_HONEYPOT)
                    segunda = self.assert_recupera_com_veredito(cenario, self.rodar(cenario))
                    self.assertEqual(segunda["etapas"]["G3"]["brutos"]["campos_nulos"], [])

    def test_g3e_codes_2_e_5000_sao_reavaliaveis_e_recuperam_com_code_1(self):
        for code, origem in ((2, "goplus_code_2"), (5000, "goplus_code_5000")):
            with self.subTest(code=code):
                cenario = Cenario()
                cenario.envelope_goplus = {"code": code, "message": "erro", "result": {}}
                primeira = self.rodar(cenario)
                self.assert_reavaliavel(cenario, primeira, [gate.NV_GOPLUS_CODIGO], {gate.NV_GOPLUS_CODIGO: origem})
                repetida = como_gravado_no_estagio(cenario, self.rodar(cenario))
                self.assertIs(descobrir.reavaliacao_recuperou(repetida), False)
                cenario.envelope_goplus = None
                self.assert_recupera_com_veredito(cenario, self.rodar(cenario))

    def test_origens_de_etapas_diferentes_juntas_continuam_reavaliaveis(self):
        code_com_sourcify = Cenario()
        sourcify_nao_verificado(code_com_sourcify, "404")
        code_com_sourcify.envelope_goplus = {"code": 5000, "message": "erro", "result": {}}
        resultado = self.rodar(code_com_sourcify)
        self.assert_reavaliavel(
            code_com_sourcify, resultado, [gate.NV_SOURCIFY, gate.NV_GOPLUS_CODIGO], {**SOURCIFY_POR_GOPLUS, gate.NV_GOPLUS_CODIGO: "goplus_code_5000"}
        )
        tres_provedores = cenario_sem("cannot_sell_all")
        tres_provedores.goplus["is_open_source"] = "0"
        resultado = self.rodar_com_status(tres_provedores, {url_honeypot(tres_provedores): 500, url_sourcify(tres_provedores): 503})
        self.assert_reavaliavel(
            tres_provedores,
            resultado,
            [gate.NV_SOURCIFY, gate.NV_ERRO_REDE, gate.NV_GOPLUS_CAMPOS_NULOS],
            {**SOURCIFY_POR_REDE, **CAMPOS_NULOS_POR_HONEYPOT},
        )

    def test_vizinhos_que_nao_sao_transitorios_nao_passam_no_predicado(self):
        fora_da_allowlist = Cenario()
        fora_da_allowlist.goplus["is_open_source"] = "0"
        resultado = self.rodar_com_falhas(fora_da_allowlist, {url_sourcify(fora_da_allowlist): http_util.HostNaoPermitido("host fora da allowlist deste comando: sourcify.dev")})
        self.assertEqual(resultado["nao_verificado"], [gate.NV_SOURCIFY])
        self.assert_nao_reavaliavel(fora_da_allowlist, resultado, falha_de_rede=False)
        for code_com_sourcify_404 in (False, True):
            with self.subTest(code=4011, sourcify_404=code_com_sourcify_404):
                cenario = Cenario()
                if code_com_sourcify_404:
                    sourcify_nao_verificado(cenario, "404")
                cenario.envelope_goplus = {"code": 4011, "message": "signature expired", "result": {}}
                resultado = self.rodar(cenario)
                self.assertIn(gate.NV_GOPLUS_CODIGO, resultado["nao_verificado"])
                self.assert_nao_reavaliavel(cenario, resultado, falha_de_rede=False)
        misto = cenario_sem("cannot_sell_all", "holders")
        resultado = self.rodar_com_status(misto, {url_honeypot(misto): 500})
        self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_ERRO_REDE, gate.NV_GOPLUS_CAMPOS_NULOS]))
        self.assert_nao_reavaliavel(misto, resultado, falha_de_rede=True)
        sem_orcamento = Cenario()
        sourcify_nao_verificado(sem_orcamento, "404")
        resultado = self.rodar(sem_orcamento, orcamento={"goplus": 0})
        self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_SOURCIFY, gate.NV_GOPLUS_ORCAMENTO]))
        self.assert_nao_reavaliavel(sem_orcamento, resultado, falha_de_rede=False)
        vetado = Cenario()
        vetado.pares_brutos = [par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, compras=80, vendas=0)]
        sourcify_nao_verificado(vetado, "404")
        resultado = self.rodar_com_status(vetado, {url_goplus(vetado): 500}, gate.MODO_INVESTIGAR)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_VETO)
        self.assertIn(gate.NV_SOURCIFY, resultado["nao_verificado"])
        self.assert_nao_reavaliavel(vetado, resultado, falha_de_rede=True)


def trocar_goplus(respostas: List[Dict[str, Any]], passos: Callable[[Any], List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    trocadas = []
    for resposta in respostas:
        if resposta["url"].startswith(f"https://{GOPLUS}/"):
            resposta = dict(resposta, sequencia=passos(resposta["dados"]))
        trocadas.append(resposta)
    return trocadas


def sourcify_404_na_rede(respostas: List[Dict[str, Any]], rede: str) -> List[Dict[str, Any]]:
    trecho = f"/contract/{comum.REDES[rede]['sourcify']}/"
    return [dict(resposta, status=404, dados={"error": "not found"}) if resposta["url"].startswith("https://sourcify.dev/") and trecho in resposta["url"] else resposta for resposta in respostas]


def falha_e_depois_responde(dados: Any) -> List[Dict[str, Any]]:
    return [{"status": 503, "dados": {"message": "indisponivel"}}, {"status": 200, "dados": dados}]


def limites_seguidos(_dados: Any) -> List[Dict[str, Any]]:
    return [{"status": 429, "dados": {}}, {"status": 429, "dados": {}}]


class ClienteQueEsgotaOPrazoNaReavaliacao:
    def __init__(self, cliente: Any, relogio: Relogio):
        self._cliente = cliente
        self._relogio = relogio

    def hosts_parados(self) -> List[str]:
        parados = self._cliente.hosts_parados()
        self._relogio.valor = PRAZO_ESGOTADO_S
        return parados

    def __getattr__(self, nome: str) -> Any:
        return getattr(self._cliente, nome)


class TesteEstagioGateComGateReal(BaseDescoberta):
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

    def cliente_registrador(self, fixtures: Path) -> Tuple[Callable[[], Any], List[ClienteRegistrador]]:
        criados: List[ClienteRegistrador] = []

        def fabrica() -> ClienteRegistrador:
            criados.append(ClienteRegistrador(offline=True, fixtures=fixtures, hosts_permitidos=http_util.HOSTS_DESCOBERTA))
            return criados[-1]

        return fabrica, criados

    def chamadas_goplus(self, cliente: ClienteRegistrador) -> int:
        return cliente.estatisticas().get(GOPLUS, {}).get("chamadas", 0)

    def gate_ck(self, run_id: str) -> Dict[str, Any]:
        return descobrir.ler_checkpoint(run_id, "gate.json")

    def assert_verificacao_ok(self, run_id: str) -> None:
        ok, erros = verificar_funil.verificar(run_id)
        self.assertTrue(ok, erros)

    def test_goplus_falha_na_primeira_passada_e_responde_na_reavaliacao(self):
        fixtures = self.manifesto(lambda respostas: sourcify_404_na_rede(trocar_goplus(respostas, falha_e_depois_responde), "base"))
        fabrica, criados = self.cliente_registrador(fixtures)
        codigo, saida = self.rodar_real(fixtures, "tudo", cliente=fabrica)
        self.assertEqual(codigo, 0, saida)
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        fila = gate_ck["fila"]
        alfa, beta = (chave for rede in ("arbitrum", "base") for chave in fila if chave.startswith(rede + ":"))
        self.assertEqual(gate_ck["reavaliados"], fila)
        self.assertEqual(gate_ck["recuperados"], fila)
        self.assertEqual(gate_ck["nao_reavaliados"], {})
        anteriores = {alfa: ([gate.NV_ERRO_REDE], {}), beta: ([gate.NV_SOURCIFY, gate.NV_ERRO_REDE], SOURCIFY_POR_GOPLUS)}
        for chave, (codigos, transitorios) in anteriores.items():
            resultado = gate_ck["resultados"][chave]
            self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["nao_verificado"])
            self.assertEqual(resultado["nv_transitorios"], {})
            self.assertEqual(sorted(resultado["tentativa_anterior"]["nao_verificado"]), sorted(codigos))
            self.assertEqual(resultado["tentativa_anterior"]["nv_transitorios"], transitorios)
            self.assertEqual(sorted(resultado["reavaliacao"]["motivos_anteriores"]), sorted(codigos))
            self.assertIs(resultado["reavaliacao"]["recuperado"], True)
            self.assertEqual(resultado["reavaliacao"]["hosts_parados_no_processo"], [])
        self.assertEqual(gate_ck["resultados"][beta]["etapas"]["G5"]["brutos"]["prova_codigo"], "goplus is_open_source")
        self.assertEqual(len(criados), 1)
        self.assertEqual(self.chamadas_goplus(criados[0]), 4)
        contagens = descobrir.registro_estagio(self.execucoes(), run_id, "gate")["contagens"]
        self.assertEqual((contagens["reavaliados"], contagens["recuperados"], contagens["aprovados"]), (2, 2, 2))
        self.assertIn("reavaliados por falha transitória: 2, recuperados: 2 (2 com veredito APROVADO ou VETO, 0 ainda NAO_VERIFICADO por outro motivo)", saida)
        self.assertIn("## 1. ", saida)
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
        self.assert_verificacao_ok(run_id)

    def test_goplus_parado_no_processo_nao_gasta_a_reavaliacao_e_o_gate_conclui(self):
        fixtures = self.manifesto(lambda respostas: trocar_goplus(respostas, limites_seguidos))
        fabrica, criados = self.cliente_registrador(fixtures)
        codigo, saida = self.rodar_real(fixtures, "tudo", cliente=fabrica)
        self.assertEqual(codigo, 0, saida)
        run_id = self.ultima_run()
        self.assertEqual(descobrir.ler_estado(run_id)["estagios"]["gate"]["estado"], "concluido")
        gate_ck = self.gate_ck(run_id)
        fila = gate_ck["fila"]
        self.assertEqual(gate_ck["nao_reavaliados"], {chave: MOTIVO_GOPLUS_PARADO for chave in fila})
        self.assertEqual((gate_ck["reavaliados"], gate_ck["recuperados"]), ([], []))
        for chave in fila:
            resultado = gate_ck["resultados"][chave]
            self.assertEqual(resultado["nao_verificado"], [gate.NV_GOPLUS_LIMITE])
            self.assertNotIn("tentativa_anterior", resultado)
            self.assertIs(descobrir.nv_reavaliavel(resultado), True)
        self.assertEqual(gate_ck["resultados"][fila[1]]["etapas"]["G3"]["brutos"]["erro"], "host parado antes da chamada")
        self.assertEqual(self.chamadas_goplus(criados[0]), 2)
        registro = descobrir.registro_estagio(self.execucoes(), run_id, "gate")
        self.assertIn(GOPLUS, registro["hosts_parados"])
        self.assertIn("sem reavaliação por host parado no processo: 2", saida)
        resumo = comum.ler_json(descobrir.caminho_run(run_id, "resumo_llm.json"))
        self.assertEqual((resumo["funil"]["sem_reavaliacao_host_parado"], resumo["funil"]["sem_reavaliacao_orcamento_goplus"]), (2, 0))
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
        self.assert_verificacao_ok(run_id)

    def test_retomada_em_processo_novo_reavalia_quem_ficou_por_host_parado(self):
        respostas_ok = self.manifesto()
        for estagio in ("coletar", "universo", "sinal"):
            codigo, saida = self.rodar_real(respostas_ok, estagio)
            self.assertEqual(codigo, 0, saida)
        run_id = self.ultima_run()
        com_parada = self.manifesto(lambda respostas: trocar_goplus(respostas, limites_seguidos))
        relogio = Relogio()
        fabrica_parada, _criados = self.cliente_registrador(com_parada)
        codigo, saida = self.rodar_real(
            com_parada, "gate", "--run-id", run_id, cliente=lambda: ClienteQueEsgotaOPrazoNaReavaliacao(fabrica_parada(), relogio), relogio=relogio
        )
        self.assertEqual(codigo, 3, saida)
        parcial = descobrir.ler_checkpoint(run_id, "gate.parcial.json")
        fila = list(parcial["resultados"])
        primeiro, segundo = fila
        self.assertEqual(parcial["nao_reavaliados"], {primeiro: MOTIVO_GOPLUS_PARADO})
        self.assertEqual(parcial["reavaliados"], [])
        self.assertEqual({chave: parcial["resultados"][chave]["nao_verificado"] for chave in fila}, {chave: [gate.NV_GOPLUS_LIMITE] for chave in fila})
        fabrica_ok, criados_ok = self.cliente_registrador(respostas_ok)
        codigo, saida = self.rodar_real(respostas_ok, "gate", "--run-id", run_id, cliente=fabrica_ok)
        self.assertEqual(codigo, 0, saida)
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["reavaliados"], [primeiro, segundo])
        self.assertEqual(gate_ck["recuperados"], [primeiro, segundo])
        self.assertEqual(gate_ck["nao_reavaliados"], {})
        for chave in (primeiro, segundo):
            resultado = gate_ck["resultados"][chave]
            self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["nao_verificado"])
            self.assertEqual(resultado["tentativa_anterior"]["nao_verificado"], [gate.NV_GOPLUS_LIMITE])
            self.assertEqual(resultado["reavaliacao"]["hosts_parados_no_processo"], [])
        self.assertEqual(self.chamadas_goplus(criados_ok[0]), 2)
        codigo, saida = self.rodar_real(respostas_ok, "exibir", "--run-id", run_id)
        self.assertEqual(codigo, 0, saida)
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
        self.assert_verificacao_ok(run_id)


class TesteReferenciaDaPoeiraSozinhaNoM4d(CasoGateC):
    def rodar_poeira_sozinha(self, total: int) -> Dict[str, Any]:
        return self.rodar(cenario_lp([destravada(1, POEIRA_DA_REFERENCIA)], total=total))

    def test_poeira_sozinha_vai_para_o_m4_mesmo_com_o_teto_acima_de_99(self):
        abaixo = self.rodar_poeira_sozinha(TOTAL_EM_QUE_O_TETO_DA_POEIRA_CHEGA_A_99 - 1)
        self.assert_caminho_m4(abaixo)
        self.assertEqual(self.cobertura(abaixo)["caso"], gate.CASO_LP_TOP_N)
        self.assertAlmostEqual(self.cobertura(abaixo)["teto_pct"], 98.97, places=9)
        self.assertIs(self.cobertura(abaixo)["atinge_minimo"], False)
        for total in (TOTAL_EM_QUE_O_TETO_DA_POEIRA_CHEGA_A_99, 50_000):
            with self.subTest(total=total):
                acima = self.rodar_poeira_sozinha(total)
                self.assert_caminho_m4(acima)
                self.assertEqual(self.cobertura(acima)["caso"], gate.CASO_LP_TOP_N)
                self.assertAlmostEqual(self.cobertura(acima)["teto_pct"], total * 0.03, places=6)
                self.assertIs(self.cobertura(acima)["atinge_minimo"], True)
                self.assertIs(self.cobertura(acima)["maximo_fora_atinge_limite_destravado"], False)
                self.assertIs(self.cobertura(acima)["lista_curta"], True)
        texto = REFERENCIA_DESCOBERTA.read_text(encoding="utf-8")
        self.assertNotIn(GENERALIZACAO_ERRADA_DA_POEIRA, texto)
        self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])


if __name__ == "__main__":
    unittest.main()
