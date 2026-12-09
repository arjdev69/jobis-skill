from __future__ import annotations

import urllib.parse
from pathlib import Path
from typing import Any, Dict, List

from test_decisoes_gate_c import cenario_lp, travada, url_goplus, url_honeypot
from test_decisoes_gate_d import CasoGateD, recusa_goplus, recusa_honeypot
from test_decisoes_reavaliacao import BaseReavaliacao, CenarioReavaliacao
from test_descobrir import url_token_pairs
from test_fichas import FICHA_ID, CasoFichas
from test_gate import Cenario, ClienteRegistrador

import descobrir
import ficha
import gate
import http_util
import linguagem
import validar_ficha

NV_HOST_NAO_PERMITIDO = "NV_HOST_NAO_PERMITIDO"
CHAMADAS_SEM_FALHA = {"goplus": 1, "honeypot": 1, "sourcify": 1, "rpc": 4}
TRECHO_ALLOWLIST = "corrija a allowlist, colete um snapshot novo e abra outra ficha"
DICA_DE_EXPLICACAO = "Registre a explicação com ficha.py definir"
RAIZ_SKILL = Path(__file__).resolve().parent.parent
CHAMADAS_ZERADAS = {"goplus": 0, "honeypot": 0, "sourcify": 0, "rpc": 0}
INICIO_DO_ITEM_G3F_NA_REFERENCIA = "- Host fora da allowlist do comando (G3f)"
FRASE_DAS_CHAMADAS_RECUSADAS = "pedido recusado pela allowlist não conta em `chamadas` do resultado do gate"
INICIO_DO_PASSO_DE_STATUS = "8. **Status.**"
FRASE_DO_HOST_NA_SKILL = "explicação não leva à tese: não peça explicação ao investidor"
FRASE_DA_EXPLICACAO_SO_PARA_SEM_TESE = "ainda aceita um texto, mas ele só tira a flag pendente: a ficha pode fechar como `sem tese`, nunca como `tese`"
FRASE_DA_ORIENTACAO_NO_STATUS = "no lugar da dica de registrar explicação"
TEXTO_ANTIGO_DO_HOST = "não se explica"


def hosts_das_rpcs(rede: str) -> set:
    return {urllib.parse.urlparse(url).hostname for url in gate.REDES[rede]["rpcs"]}


def dez_entradas(percent: str) -> List[Dict[str, Any]]:
    return [travada(indice, percent) for indice in range(10)]


class TesteChamadasRecusadasPelaAllowlistNaoContam(CasoGateD):
    def rodar_com_allowlist(self, bloqueados: set, orcamento: Dict[str, Any]) -> Dict[str, Any]:
        cenario = Cenario()
        cliente = ClienteRegistrador(offline=True, fixtures=self.criar_fixtures(cenario.respostas()), hosts_permitidos=http_util.HOSTS_DESCOBERTA - bloqueados)
        return self.rodar(cenario, cliente=cliente, orcamento=orcamento)

    def test_cliente_real_com_goplus_ou_honeypot_fora_da_allowlist(self):
        for host, provedor in (("api.gopluslabs.io", "goplus"), ("api.honeypot.is", "honeypot"), ("sourcify.dev", "sourcify")):
            with self.subTest(host=host):
                orcamento = {"goplus": 25}
                resultado = self.rodar_com_allowlist({host}, orcamento)
                self.assertEqual(resultado["chamadas"], dict(CHAMADAS_SEM_FALHA, **{provedor: 0}))
                self.assertEqual(orcamento["goplus"], 25 if provedor == "goplus" else 24)

    def test_rpc_fora_da_allowlist_nao_conta_chamada(self):
        resultado = self.rodar_com_allowlist(hosts_das_rpcs("ethereum"), {"goplus": 25})
        self.assertEqual(resultado["chamadas"]["rpc"], 0)
        self.assertEqual(resultado["chamadas"]["goplus"], 1)

    def test_nenhum_pedido_recusado_conta_e_a_referencia_diz_isso(self):
        orcamento = {"goplus": 25}
        bloqueados = {"api.gopluslabs.io", "api.honeypot.is", "sourcify.dev"} | hosts_das_rpcs("ethereum")
        resultado = self.rodar_com_allowlist(bloqueados, orcamento)
        self.assertEqual(resultado["chamadas"], CHAMADAS_ZERADAS)
        self.assertEqual(orcamento["goplus"], 25)
        referencia = (RAIZ_SKILL / "references" / "descoberta.md").read_text(encoding="utf-8")
        item_g3f = [linha for linha in referencia.splitlines() if linha.startswith(INICIO_DO_ITEM_G3F_NA_REFERENCIA)]
        self.assertEqual(len(item_g3f), 1)
        self.assertIn(FRASE_DAS_CHAMADAS_RECUSADAS, item_g3f[0])
        self.assertEqual(linguagem.ocorrencias_proibidas(item_g3f[0]), [])

    def test_recusa_simulada_nao_conta_e_erro_http_continua_contando(self):
        cenario = Cenario()
        recusado = self.rodar_com_falhas(cenario, {url_goplus(cenario): recusa_goplus(cenario), url_honeypot(cenario): recusa_honeypot(cenario)})
        self.assertEqual(recusado["nao_verificado"], [NV_HOST_NAO_PERMITIDO])
        self.assertEqual((recusado["chamadas"]["goplus"], recusado["chamadas"]["honeypot"]), (0, 0))
        com_erro_http = self.rodar_com_status(cenario, {url_goplus(cenario): 503, url_honeypot(cenario): 500})
        self.assertEqual((com_erro_http["chamadas"]["goplus"], com_erro_http["chamadas"]["honeypot"]), (1, 1))


class TesteM4fSomaComArredondamentoDeFloat(CasoGateD):
    def test_soma_decimal_de_101_com_float_acima_de_101_e_aceita(self):
        for total, caso in ((10, gate.CASO_LP_LISTA_COMPLETA), (None, gate.CASO_LP_TOTAL_DESCONHECIDO), (11, gate.CASO_LP_TOP_N)):
            with self.subTest(caso):
                cenario = cenario_lp(dez_entradas("0.101"), total=total) if total is not None else cenario_lp(dez_entradas("0.101"))
                resultado = self.rodar(cenario)
                cobertura = self.cobertura(resultado)
                self.assertEqual(cobertura["caso"], caso)
                self.assertGreater(cobertura["cobertura_fungivel_pct"], cobertura["maximo_pct"])
                self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 101.0, places=9)
                self.assertIs(cobertura["soma_acima_do_maximo"], False)
                self.assert_avaliada(resultado)

    def test_soma_logo_acima_de_101_continua_indo_para_o_m4(self):
        for total in (10, 11):
            with self.subTest(total=total):
                resultado = self.rodar(cenario_lp(dez_entradas("0.1011"), total=total))
                cobertura = self.cobertura(resultado)
                self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 101.1, places=9)
                self.assertIs(cobertura["soma_acima_do_maximo"], True)
                self.assert_caminho_m4(resultado)


class TesteTokenPairsForaDaAllowlistNaoERede(BaseReavaliacao):
    def test_token_pairs_fora_da_allowlist_nao_marca_falha_de_rede_nem_reavalia(self):
        cenario = CenarioReavaliacao({}, {0: [http_util.HostNaoPermitido("host fora da allowlist deste comando: api.dexscreener.com"), None]})
        alfa = cenario.chave(0)
        self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        resultado = gate_ck["resultados"][alfa]
        self.assertEqual(resultado["nao_verificado"], [descobrir.NV_LIQUIDEZ])
        self.assertNotIn("falha_de_rede_token_pairs", resultado)
        self.assertNotIn("erro_http", resultado)
        self.assertNotIn("tentativa_anterior", resultado)
        self.assertIs(descobrir.nv_reavaliavel(resultado), False)
        self.assertIs(descobrir.tem_falha_de_rede(resultado), False)
        self.assertEqual(gate_ck["reavaliados"], [])
        self.assertEqual(gate_ck["nao_reavaliados"], {})
        self.assertEqual(cenario.chamadas["pares:" + alfa], 1)
        self.assert_verificacao_ok(run_id)

    def test_erro_http_no_token_pairs_continua_reavaliado(self):
        tokens_url = url_token_pairs("arbitrum", "0x" + "00" * 20)
        cenario = CenarioReavaliacao({}, {0: [http_util.ErroHttp(503, tokens_url, "indisponivel"), None]})
        alfa = cenario.chave(0)
        self.rodar_ok(cenario, "tudo")
        gate_ck = self.gate_ck(self.ultima_run())
        self.assertIs(gate_ck["resultados"][alfa]["tentativa_anterior"]["falha_de_rede_token_pairs"], True)
        self.assertEqual(gate_ck["reavaliados"], [alfa])


class TesteOrientacaoDaAllowlistNaFicha(CasoFichas):
    def gate_nao_verificado(self, *codigos: str):
        def ajustar(snapshot: dict) -> None:
            snapshot["gate"]["veredito"] = "NAO_VERIFICADO"
            snapshot["gate"]["nao_verificado"] = list(codigos)

        return ajustar

    def test_faltas_da_tese_orientam_a_corrigir_a_allowlist(self):
        dados = {"ficha_id": "ficha-sintetica", "gate": {"veredito": "NAO_VERIFICADO", "nao_verificado": [NV_HOST_NAO_PERMITIDO]}}
        faltas = ficha.requisitos_tese_faltantes(dados)
        self.assertIn("gate NAO_VERIFICADO em item que explicação não resolve: " + NV_HOST_NAO_PERMITIDO, faltas)
        self.assertIn(ficha.ORIENTACAO_NV_HOST_NAO_PERMITIDO, faltas)
        self.assertIn(TRECHO_ALLOWLIST, ficha.ORIENTACAO_NV_HOST_NAO_PERMITIDO)
        self.assertEqual(linguagem.ocorrencias_proibidas(ficha.ORIENTACAO_NV_HOST_NAO_PERMITIDO), [])
        so_identidade = {"ficha_id": "ficha-sintetica", "gate": {"veredito": "NAO_VERIFICADO", "nao_verificado": ["NV_IDENTIDADE"]}}
        self.assertNotIn(ficha.ORIENTACAO_NV_HOST_NAO_PERMITIDO, ficha.requisitos_tese_faltantes(so_identidade))

    def test_status_com_host_fora_da_allowlist_orienta_sem_pedir_explicacao(self):
        self.fluxo_ate_tese(ajustar=self.gate_nao_verificado(NV_HOST_NAO_PERMITIDO))
        for pedido in ("tese", "sem tese"):
            with self.subTest(pedido=pedido):
                codigo, _saida, erro = self.rodar(ficha, "status", FICHA_ID, pedido)
                self.assertEqual(codigo, 1)
                self.assertIn("não investigável", erro)
                self.assertIn(TRECHO_ALLOWLIST, erro)
                self.assertNotIn(DICA_DE_EXPLICACAO, erro)
                self.assertEqual(linguagem.ocorrencias_proibidas(erro), [])
                dados = self.ler_ficha()
                self.assertEqual(dados["status"], "não investigável")
                self.assertIn(TRECHO_ALLOWLIST, dados["status_motivo"])
        ok, falhas = validar_ficha.validar(FICHA_ID)
        self.assertTrue(ok, falhas)
        self.assertIn(TRECHO_ALLOWLIST, self.ler_md())

    def test_status_com_host_fora_e_outro_nv_tambem_orienta_sem_pedir_explicacao(self):
        self.fluxo_ate_tese(ajustar=self.gate_nao_verificado(NV_HOST_NAO_PERMITIDO, "NV_GOPLUS_CAMPOS_NULOS"))
        codigo, _saida, erro = self.rodar(ficha, "status", FICHA_ID, "tese")
        self.assertEqual(codigo, 1)
        self.assertIn(TRECHO_ALLOWLIST, erro)
        self.assertNotIn(DICA_DE_EXPLICACAO, erro)

    def test_status_sem_host_fora_da_allowlist_mantem_a_dica_de_explicacao(self):
        self.fluxo_ate_tese(ajustar=self.gate_nao_verificado("NV_GOPLUS_CAMPOS_NULOS"))
        codigo, _saida, erro = self.rodar(ficha, "status", FICHA_ID, "tese")
        self.assertEqual(codigo, 1)
        self.assertIn(DICA_DE_EXPLICACAO, erro)
        self.assertNotIn(TRECHO_ALLOWLIST, erro)
        self.assertNotIn(TRECHO_ALLOWLIST, self.ler_ficha()["status_motivo"])

    def test_explicacao_registrada_so_fecha_sem_tese_e_a_documentacao_diz_isso(self):
        self.fluxo_ate_tese(ajustar=self.gate_nao_verificado(NV_HOST_NAO_PERMITIDO))
        codigo, _saida, erro = self.definir("explicacoes_gate", {NV_HOST_NAO_PERMITIDO: "Allowlist do comando sem o GoPlus nesta coleta."})
        self.assertEqual(codigo, 0, erro)
        self.assertEqual(ficha.pendencias_gate(self.ler_ficha()), [])
        codigo, _saida, erro = self.rodar(ficha, "status", FICHA_ID, "tese")
        self.assertEqual(codigo, 1)
        self.assertIn("explicação não resolve: " + NV_HOST_NAO_PERMITIDO, erro)
        self.assertIn(TRECHO_ALLOWLIST, erro)
        self.assertEqual(self.ler_ficha()["status"], ficha.STATUS_RASCUNHO)
        codigo, _saida, erro = self.rodar(ficha, "status", FICHA_ID, "sem tese")
        self.assertEqual(codigo, 0, erro)
        self.assertEqual(self.ler_ficha()["status"], ficha.STATUS_SEM_TESE)
        ok, falhas = validar_ficha.validar(FICHA_ID)
        self.assertTrue(ok, falhas)
        dados = self.ler_ficha()
        for codigo_nv in ficha.NV_SEM_EXPLICACAO_POSSIVEL:
            with self.subTest(codigo=codigo_nv):
                variante = dict(dados, gate=dict(dados["gate"], nao_verificado=[codigo_nv]), explicacoes_gate={codigo_nv: "Texto sintético."})
                self.assertEqual(ficha.avaliar_status(variante, ficha.STATUS_SEM_TESE), (ficha.STATUS_SEM_TESE, []))
                final, faltas = ficha.avaliar_status(variante, ficha.STATUS_TESE)
                self.assertIsNone(final)
                self.assertIn("gate NAO_VERIFICADO em item que explicação não resolve: " + codigo_nv, faltas)
        skill = (RAIZ_SKILL / "SKILL.md").read_text(encoding="utf-8")
        passo_de_status = [linha for linha in skill.splitlines() if linha.startswith(INICIO_DO_PASSO_DE_STATUS)]
        self.assertEqual(len(passo_de_status), 1)
        self.assertIn(NV_HOST_NAO_PERMITIDO, passo_de_status[0])
        self.assertIn(FRASE_DO_HOST_NA_SKILL, passo_de_status[0])
        self.assertIn(TRECHO_ALLOWLIST, passo_de_status[0])
        self.assertNotIn(TEXTO_ANTIGO_DO_HOST, passo_de_status[0])
        referencia = (RAIZ_SKILL / "references" / "ficha.md").read_text(encoding="utf-8")
        itens_do_host = [linha for linha in referencia.splitlines() if NV_HOST_NAO_PERMITIDO in linha]
        self.assertTrue(itens_do_host)
        for linha in itens_do_host:
            self.assertNotIn(TEXTO_ANTIGO_DO_HOST, linha)
        self.assertTrue(any(FRASE_DA_EXPLICACAO_SO_PARA_SEM_TESE in linha for linha in itens_do_host))
        self.assertTrue(any(FRASE_DA_ORIENTACAO_NO_STATUS in linha and "`status_motivo`" in linha for linha in itens_do_host))
        for linha in passo_de_status + itens_do_host:
            self.assertEqual(linguagem.ocorrencias_proibidas(linha), [])
