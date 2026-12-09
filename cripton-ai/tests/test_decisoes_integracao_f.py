from __future__ import annotations

import contextlib
import io
import json
import unittest
from typing import Any, Dict, List, Optional, Tuple
from unittest import mock

from apoio import RAIZ_SKILL, carregar_fixture, resposta_fixture
from test_decisoes_gate_f import DESTINO_FORA, DETALHE_DO_DESVIO, HOST_FORA, TIPO_DESVIO, RedeFalsa, SemRedeReal
from test_decisoes_integracao_d import cenario_com_v2_menor_par
from test_descobrir import BaseDescoberta, manifesto_ponta_a_ponta
from test_gate import Cenario
from test_integracao import URL_CAMBIO_AS_OF, CasoIntegracao, cenario_lp_v2_unico, executar
from test_snapshot import respostas_coleta

import cenarios
import comum
import descobrir
import ficha
import gate
import http_util
import linguagem
import protocolo as protocolo_descoberta
import snapshot
import validar_ficha
import verificar_funil

GOPLUS = "api.gopluslabs.io"
ORCAMENTO_GOPLUS_DO_PROTOCOLO = 25
CHAMADAS_DO_TOKEN_COM_HONEYPOT = {"goplus": 1, "honeypot": 1, "sourcify": 1, "rpc": 4}
FIXTURE_M4G = "goplus_lp_nft_soma_acima_queimada_80_e_travada_70.json"
LIMITE_TEXTO_NA_COPIA_DA_FICHA = 160
DESTINO_PERMITIDO = "https://api.honeypot.is/v2/desvio-sintetico"


def erro_http_do_desvio(status: int) -> Dict[str, Any]:
    return {"tipo": TIPO_DESVIO, "status": status, "detalhe": DETALHE_DO_DESVIO, "host_destino": HOST_FORA}


class TesteG3hDoClienteRealAoEstagioGate(SemRedeReal, BaseDescoberta):
    def setUp(self) -> None:
        super().setUp()
        self.respostas = manifesto_ponta_a_ponta(protocolo_descoberta.carregar()[0])

    def rodar_tudo(self, desvios: Optional[Dict[str, Tuple[int, str]]] = None) -> Tuple[str, Dict[str, Any], List[http_util.Cliente], RedeFalsa]:
        self.trocar_pasta_dados()
        fixtures = self.criar_fixtures(self.respostas)
        rede = RedeFalsa(self.respostas, desvios or {}, {})
        criados: List[http_util.Cliente] = []

        def fabrica() -> http_util.Cliente:
            cliente = http_util.Cliente(hosts_permitidos=http_util.HOSTS_DESCOBERTA, usar_cache=False, guardar_bruto=False, dormir=lambda _segundos: None)
            cliente._opener.add_handler(rede)
            criados.append(cliente)
            return cliente

        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = descobrir.main(["tudo", "--offline", "--fixtures", str(fixtures)], fabrica_cliente=fabrica)
        self.assertEqual(codigo, 0, saida.getvalue())
        self.assertEqual(rede.inesperados, [])
        self.assertFalse(any(HOST_FORA in pedido for pedido in rede.pedidos), rede.pedidos)
        self.assertEqual(len(criados), 1)
        self.assertEqual(linguagem.ocorrencias_proibidas(saida.getvalue()), [])
        run_id = self.ultima_run()
        ok, erros = verificar_funil.verificar(run_id)
        self.assertTrue(ok, erros)
        return saida.getvalue(), descobrir.ler_checkpoint(run_id, "gate.json"), criados, rede

    def fila_por_rede(self, gate_ck: Dict[str, Any]) -> Dict[str, str]:
        return {comum.separar_asset_key(chave)[0]: chave for chave in gate_ck["fila"]}

    def url_goplus_do_token(self, chave: str) -> str:
        rede, endereco = comum.separar_asset_key(chave)
        return gate.url_goplus(rede, endereco)

    def test_sem_desvio_a_rede_falsa_aprova_os_dois_tokens(self):
        _saida, gate_ck, criados, rede = self.rodar_tudo()
        fila = self.fila_por_rede(gate_ck)
        self.assertEqual(set(fila), {"arbitrum", "base"})
        for chave in fila.values():
            resultado = gate_ck["resultados"][chave]
            self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["nao_verificado"])
            self.assertEqual(resultado["chamadas"]["goplus"], 1)
            self.assertEqual(rede.pedidos.count(self.url_goplus_do_token(chave)), 1)
        self.assertEqual(gate_ck["orcamento_restante"]["goplus"], ORCAMENTO_GOPLUS_DO_PROTOCOLO - len(fila))
        self.assertEqual(criados[0].estatisticas()[GOPLUS]["chamadas"], len(fila))

    def test_goplus_desviado_para_fora_da_allowlist_fica_nv_host_nao_permitido_sem_reavaliacao(self):
        _saida, controle, _criados, _rede = self.rodar_tudo()
        chave = self.fila_por_rede(controle)["base"]
        url = self.url_goplus_do_token(chave)
        saida, gate_ck, criados, rede = self.rodar_tudo({url: (302, DESTINO_FORA)})
        run_id = self.ultima_run()
        resultado = gate_ck["resultados"][chave]
        self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO)
        self.assertEqual(resultado["vetos"], [])
        self.assertEqual(resultado["nao_verificado"], [gate.NV_HOST_NAO_PERMITIDO])
        self.assertEqual(resultado["nv_transitorios"], {})
        self.assertEqual(resultado["chamadas"], CHAMADAS_DO_TOKEN_COM_HONEYPOT)
        g3 = resultado["etapas"]["G3"]
        self.assertEqual(g3["nao_verificado"], [gate.NV_HOST_NAO_PERMITIDO])
        self.assertEqual(g3["brutos"]["erro"], gate.ERRO_HOST_FORA_DA_ALLOWLIST)
        self.assertEqual(g3["brutos"]["erro_http"], erro_http_do_desvio(302))
        self.assertNotIn("valor-sintetico", json.dumps(resultado))
        self.assertEqual(resultado["etapas"]["G4"]["estado"], gate.ESTADO_OK)
        self.assertEqual(resultado["etapas"]["G5"]["estado"], gate.ESTADO_OK)
        self.assertIs(descobrir.nv_reavaliavel(resultado), False)
        self.assertIs(descobrir.tem_falha_de_rede(resultado), False)
        self.assertNotIn("tentativa_anterior", resultado)
        self.assertNotIn("reavaliacao", resultado)
        self.assertEqual((gate_ck["reavaliados"], gate_ck["recuperados"], gate_ck["nao_reavaliados"]), ([], [], {}))
        self.assertEqual(gate_ck["orcamento_restante"]["goplus"], ORCAMENTO_GOPLUS_DO_PROTOCOLO - len(gate_ck["fila"]))
        self.assertEqual(gate_ck["orcamento_restante"]["goplus"], controle["orcamento_restante"]["goplus"])
        self.assertEqual(g3["brutos"]["orcamento_goplus_antes"], controle["resultados"][chave]["etapas"]["G3"]["brutos"]["orcamento_goplus_antes"])
        self.assertEqual(rede.pedidos.count(url), 1)
        estatisticas = criados[0].estatisticas()[GOPLUS]
        self.assertEqual((estatisticas["chamadas"], estatisticas["erros"]), (len(gate_ck["fila"]), 1))
        outro = gate_ck["resultados"][self.fila_por_rede(gate_ck)["arbitrum"]]
        self.assertEqual(outro["veredito"], gate.VEREDITO_APROVADO, outro["nao_verificado"])
        registro = descobrir.registro_estagio(self.execucoes(), run_id, "gate")
        self.assertEqual((registro["contagens"]["reavaliados"], registro["contagens"]["recuperados"]), (0, 0))
        self.assertEqual(registro["hosts_parados"], [])
        self.assertIn("reavaliados por falha transitória: 0, recuperados: 0", saida)
        self.assertNotIn(comum.separar_asset_key(chave)[1], saida)

    def test_desvio_para_host_permitido_continua_falha_de_rede_reavaliada(self):
        _saida, controle, _criados, _rede = self.rodar_tudo()
        chave = self.fila_por_rede(controle)["base"]
        url = self.url_goplus_do_token(chave)
        _saida, gate_ck, _criados, rede = self.rodar_tudo({url: (302, DESTINO_PERMITIDO)})
        resultado = gate_ck["resultados"][chave]
        self.assertEqual(resultado["nao_verificado"], [gate.NV_ERRO_REDE])
        self.assertEqual(resultado["tentativa_anterior"]["nao_verificado"], [gate.NV_ERRO_REDE])
        erro_http = resultado["etapas"]["G3"]["brutos"]["erro_http"]
        self.assertEqual((erro_http["tipo"], erro_http["status"]), ("ErroHttp", 302))
        self.assertNotIn("host_destino", erro_http)
        self.assertEqual(gate_ck["reavaliados"], [chave])
        self.assertEqual(rede.pedidos.count(url), 2)
        self.assertEqual(gate_ck["orcamento_restante"]["goplus"], controle["orcamento_restante"]["goplus"] - 1)


class TesteM4gAteAFicha(CasoIntegracao):
    def setUp(self) -> None:
        super().setUp()
        self.rodar(ficha, "config", "--ordem-usd", "500", "--limite-perda-pct", "50")

    def iniciar(self, cenario: Any) -> Tuple[str, Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
        ficha_id = self.iniciar_ficha(cenario)
        documento = self.ler_ficha(ficha_id)
        snapshot_gravado = comum.ler_json(self.dados / "fichas" / ficha_id / "snapshot.json")
        return ficha_id, documento, documento["gate"]["etapas"]["G3"]["brutos"], snapshot_gravado["gate"]["etapas"]["G3"]["brutos"]

    def assert_cobertura_da_rodada_7(self, cobertura: Dict[str, Any]) -> None:
        self.assertEqual(cobertura["regra_cobertura"], gate.REGRA_LP_COM_NFT)
        self.assertEqual(cobertura["contagem"], gate.CONTAGEM_SO_QUEIMADAS_OU_TRAVADAS)
        self.assertEqual((cobertura["n_fungiveis"], cobertura["n_fungiveis_sem_percentual_valido"]), (2, 0))
        self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 150.0, places=9)
        self.assertAlmostEqual(cobertura["cobertura_usada_pct"], 150.0, places=9)
        self.assertEqual(cobertura["maximo_pct"], 101.0)
        self.assertEqual((cobertura["atinge_minimo"], cobertura["soma_acima_do_maximo"], cobertura["avaliado"]), (True, True, False))

    def fechar_rascunho(self, ficha_id: str) -> None:
        self.rodar(ficha, "render", ficha_id)
        codigo, saida, erro = executar(validar_ficha, [ficha_id])
        self.assertEqual(codigo, 0, saida + erro)
        self.assert_saidas_sem_vocabulario_proibido()

    def test_nft_com_soma_fungivel_de_150_vai_para_o_m4_e_e_explicavel_na_ficha(self):
        ficha_id, documento, brutos, brutos_snapshot = self.iniciar(cenario_lp_v2_unico("9c", "LPNS", "Soma Nft Sintetica", FIXTURE_M4G))
        resultado_gate = documento["gate"]
        self.assertEqual(resultado_gate["veredito"], gate.VEREDITO_NAO_VERIFICADO)
        self.assertEqual((resultado_gate["vetos"], resultado_gate["nao_verificado"]), ([], [gate.NV_GOPLUS_CAMPOS_NULOS]))
        self.assertNotIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, resultado_gate["rotulos"])
        self.assertEqual(brutos["campos_nulos"], ["lp_holders"])
        cobertura = brutos_snapshot["lp_v2_cobertura_fungivel"]
        self.assert_cobertura_da_rodada_7(cobertura)
        self.assertEqual(cobertura["efeito"], gate.NV_GOPLUS_CAMPOS_NULOS)
        self.assertIs(brutos_snapshot["lp_v2_sem_avaliacao"]["v2_maior_par"], True)
        motivo = f"{gate.MOTIVO_LP_NAO_AVALIADO} ({gate.MOTIVO_LP_COM_NFT_SOMA_ACIMA}); {gate.MOTIVO_LP_V2_MAIOR_PAR}"
        self.assertEqual(brutos_snapshot["lp_v2_sem_avaliacao"]["motivo"], motivo)
        copia = brutos["lp_v2_sem_avaliacao"]["motivo"]
        self.assertTrue(copia.startswith(f"{gate.MOTIVO_LP_NAO_AVALIADO} ({gate.MOTIVO_LP_COM_NFT_SOMA_ACIMA[:60]}"), copia)
        self.assertLessEqual(len(copia), LIMITE_TEXTO_NA_COPIA_DA_FICHA)
        self.assertIs(brutos["lp_v2_cobertura_fungivel"]["soma_acima_do_maximo"], True)
        self.assertEqual(ficha.checagens_que_nao_rodaram(resultado_gate), [])
        self.assertEqual(ficha.pendencias_gate(documento), [gate.NV_GOPLUS_CAMPOS_NULOS])
        explicacao = {gate.NV_GOPLUS_CAMPOS_NULOS: "Lista de holders de LP do GoPlus com posição NFT e entradas fungíveis somando mais de 101%; LP conferido à parte."}
        self.rodar(ficha, "definir", ficha_id, "explicacoes_gate", self.arquivo("explicacoes.json", explicacao))
        self.assertEqual(ficha.pendencias_gate(self.ler_ficha(ficha_id)), [])
        saida, erro = self.rodar(ficha, "status", ficha_id, "tese", esperado=1)
        self.assertNotIn("flag crítica do gate sem explicação", saida + erro)
        self.assertNotIn("explicação não resolve", saida + erro)
        self.assertEqual(self.ler_ficha(ficha_id)["status"], ficha.STATUS_RASCUNHO)
        self.fechar_rascunho(ficha_id)

    def test_nft_com_soma_fungivel_de_150_e_v2_menor_par_so_leva_o_rotulo(self):
        ficha_id, documento, brutos, brutos_snapshot = self.iniciar(cenario_com_v2_menor_par("9d", "LPNR", "Rotulo Nft Sintetico", FIXTURE_M4G))
        resultado_gate = documento["gate"]
        self.assertEqual(resultado_gate["veredito"], gate.VEREDITO_APROVADO, resultado_gate["nao_verificado"])
        self.assertIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, resultado_gate["rotulos"])
        cobertura = brutos_snapshot["lp_v2_cobertura_fungivel"]
        self.assert_cobertura_da_rodada_7(cobertura)
        self.assertEqual(cobertura["efeito"], gate.ROTULO_LP_V2_SEM_AVALIACAO)
        self.assertIs(brutos_snapshot["lp_v2_sem_avaliacao"]["v2_maior_par"], False)
        self.assertEqual(brutos_snapshot["lp_v2_sem_avaliacao"]["motivo"], f"{gate.MOTIVO_LP_NAO_AVALIADO} ({gate.MOTIVO_LP_COM_NFT_SOMA_ACIMA}); {gate.MOTIVO_LP_V2_MENOR}")
        self.assertEqual(ficha.pendencias_gate(documento), [])
        self.fechar_rascunho(ficha_id)
        self.assertIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, (self.dados / "fichas" / ficha_id / "ficha.md").read_text(encoding="utf-8"))

    def test_nft_com_soma_fungivel_exatamente_101_continua_avaliado(self):
        cenario = cenario_lp_v2_unico("9e", "LPNL", "Limite Nft Sintetico", FIXTURE_M4G)
        cenario.goplus["lp_holders"][1]["percent"] = "0.600000000000000000"
        cenario.goplus["lp_holders"][2]["percent"] = "0.410000000000000000"
        ficha_id, documento, brutos, brutos_snapshot = self.iniciar(cenario)
        resultado_gate = documento["gate"]
        self.assertEqual(resultado_gate["veredito"], gate.VEREDITO_APROVADO, resultado_gate["nao_verificado"])
        self.assertNotIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, resultado_gate["rotulos"])
        cobertura = brutos_snapshot["lp_v2_cobertura_fungivel"]
        self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 101.0, places=9)
        self.assertEqual((cobertura["maximo_pct"], cobertura["soma_acima_do_maximo"], cobertura["atinge_minimo"], cobertura["avaliado"]), (101.0, False, True, True))
        self.assertEqual(cobertura["efeito"], gate.EFEITO_LP_AVALIADO_PELOS_FUNGIVEIS)
        self.assertNotIn("lp_v2_sem_avaliacao", brutos)
        self.assertEqual(ficha.pendencias_gate(documento), [])
        self.fechar_rascunho(ficha_id)


class TesteG3hDoSnapshotAFicha(SemRedeReal, CasoIntegracao):
    def coletar_com_goplus_desviado(self, cenario: Cenario) -> Tuple[str, RedeFalsa]:
        respostas = respostas_coleta(cenario)
        respostas.append(resposta_fixture(URL_CAMBIO_AS_OF, carregar_fixture("cenarios", "cambio_dia_util.json")))
        self.usar_fixtures(respostas)
        rede = RedeFalsa(respostas, {gate.url_goplus(cenario.rede, cenario.endereco): (302, DESTINO_FORA)}, {})

        def criar_cliente(_argumentos: Any) -> snapshot.ClienteRegistrado:
            cliente = snapshot.ClienteRegistrado(hosts_permitidos=http_util.HOSTS_DESCOBERTA, usar_cache=False, dormir=lambda _segundos: None)
            cliente._opener.add_handler(rede)
            return cliente

        with mock.patch.object(snapshot, "_criar_cliente", criar_cliente):
            self.rodar(snapshot, "coletar", f"{cenario.rede}:{cenario.endereco}", "--origem", "amigo")
        self.assertEqual(rede.inesperados, [])
        self.assertFalse(any(HOST_FORA in pedido for pedido in rede.pedidos), rede.pedidos)
        prefixo = comum.para_datetime(comum.agora_utc()).strftime("%Y%m%dT%H%M%SZ")
        return f"{prefixo}-{cenario.rede}-{cenario.endereco[2:10]}", rede

    def test_goplus_desviado_no_investigar_chega_a_ficha_como_nv_host_nao_permitido(self):
        self.rodar(ficha, "config", "--ordem-usd", "500", "--limite-perda-pct", "50")
        cenario = Cenario()
        ficha_id, rede = self.coletar_com_goplus_desviado(cenario)
        self.assertEqual(rede.pedidos.count(gate.url_goplus(cenario.rede, cenario.endereco)), 1)
        gravado = comum.ler_json(self.dados / "fichas" / ficha_id / "snapshot.json")["gate"]
        self.assertEqual(gravado["nao_verificado"], [gate.NV_HOST_NAO_PERMITIDO])
        self.assertEqual(gravado["chamadas"]["goplus"], 1)
        self.assertEqual(gravado["etapas"]["G3"]["brutos"]["erro_http"], erro_http_do_desvio(302))
        self.rodar(cenarios, "calcular", "--ficha", ficha_id)
        self.rodar(ficha, "iniciar", ficha_id, "--modelo", "modelo-integracao")
        documento = self.ler_ficha(ficha_id)
        self.assertEqual(documento["gate"]["nao_verificado"], [gate.NV_HOST_NAO_PERMITIDO])
        self.assertEqual(ficha.pendencias_gate(documento), [gate.NV_HOST_NAO_PERMITIDO])
        copia = documento["gate"]["etapas"]["G3"]["brutos"]["erro_http"]
        self.assertEqual((copia["tipo"], copia["status"]), (TIPO_DESVIO, 302))
        _saida, erro = self.rodar(ficha, "status", ficha_id, "sem tese", esperado=1)
        self.assertIn(ficha.ORIENTACAO_NV_HOST_NAO_PERMITIDO, erro)
        self.assertEqual(self.ler_ficha(ficha_id)["status"], ficha.STATUS_NAO_INVESTIGAVEL)
        self.assertIn(ficha.ORIENTACAO_NV_HOST_NAO_PERMITIDO, self.ler_ficha(ficha_id)["status_motivo"])
        self.assert_saidas_sem_vocabulario_proibido()


class TesteDocumentacaoDaM4gEDaG3h(unittest.TestCase):
    def test_skill_e_referencias_trazem_o_valor_novo_e_as_duas_regras(self):
        valor = protocolo_descoberta.carregar()[0]["gate"]["lp_cobertura_com_nft"]
        self.assertEqual(valor, gate.REGRA_LP_COM_NFT)
        textos = {nome: (RAIZ_SKILL / nome).read_text(encoding="utf-8") for nome in ("SKILL.md", "references/descoberta.md", "references/ficha.md")}
        for nome in ("SKILL.md", "references/descoberta.md"):
            with self.subTest(nome):
                self.assertIn(f"`gate.lp_cobertura_com_nft = {valor}`", textos[nome])
                self.assertNotIn(f"`gate.lp_cobertura_com_nft = {gate.CONTAGEM_SO_QUEIMADAS_OU_TRAVADAS}`", textos[nome])
                self.assertIn("M4g", textos[nome])
                self.assertIn("G3h", textos[nome])
                self.assertIn(TIPO_DESVIO, textos[nome])
        self.assertIn("M4g", textos["references/ficha.md"])
        self.assertIn("G3h", textos["references/ficha.md"])
        self.assertIn(json.dumps(erro_http_do_desvio(302)).replace("302", "<30x>").replace(HOST_FORA, "<host>"), textos["references/descoberta.md"])
        for nome, texto in textos.items():
            with self.subTest(nome):
                self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])


if __name__ == "__main__":
    unittest.main()
