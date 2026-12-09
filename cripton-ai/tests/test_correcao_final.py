from __future__ import annotations

import json

from apoio import CasoComDados, resposta_fixture
from test_descobrir import BaseDescoberta, CenarioFalso, tokens_padrao

import http_util
import linguagem
import quarentena

AVISO_SEM_MEDICAO = "nenhuma run --medir registrada"


class TesteChaveComEspacosDeControle(CasoComDados):
    def test_tab_e_quebra_de_linha_valem_como_espaco_na_comparacao(self):
        self.assertEqual(quarentena.chave_de_comparacao("Alfa\tBeta"), quarentena.chave_de_comparacao("alfa beta"))
        self.assertEqual(quarentena.chave_de_comparacao("Alfa\nBeta"), quarentena.chave_de_comparacao("Alfa Beta"))
        self.assertNotEqual(quarentena.chave_de_comparacao("Alfa\tBeta"), quarentena.chave_de_comparacao("AlfaBeta"))
        self.assertTrue(quarentena.campo_contem_trecho({"name": "Alfa\tBeta Token"}, "name", "alfa beta", 3))

    def test_chave_nova_tem_prefixo_proprio_e_as_antigas_nao_valem(self):
        chave = quarentena.chave_de_comparacao("TKN")
        self.assertTrue(chave.startswith("k3:"))
        self.assertTrue(quarentena.eh_chave_de_comparacao(chave))
        for antigo in ("k1:", "k2:"):
            self.assertFalse(quarentena.eh_chave_de_comparacao(antigo + chave[3:]))

    def test_aspas_que_a_exibicao_apaga_saem_da_chave(self):
        for simbolo in ('US"DT', "US'DT", "US`DT", "US\u201cDT", "US\u00abDT", "US\u2019DT"):
            with self.subTest(simbolo=simbolo):
                self.assertEqual(quarentena.chave_de_comparacao(simbolo), quarentena.chave_de_comparacao("USDT"))


class TesteFixtureComArquivoAusente(CasoComDados):
    def test_arquivo_inexistente_ou_fora_da_pasta_e_erro_de_configuracao(self):
        for arquivo in ("nao_existe.json", "../fora.json"):
            with self.subTest(arquivo=arquivo):
                pasta = self.criar_fixtures([resposta_fixture("https://api.exemplo.invalido/x", arquivo=arquivo)])
                (pasta.parent / "fora.json").write_text("{}", encoding="utf-8")
                with self.assertRaises(http_util.ErroConfiguracao):
                    http_util.validar_pasta_de_fixtures(pasta)

    def test_caminhos_patologicos_viram_erro_de_configuracao(self):
        casos = {"nul": "a\u0000b.json", "nome_longo": "a" * 300 + ".json", "laco": "laco.json"}
        for nome, arquivo in casos.items():
            with self.subTest(caso=nome):
                pasta = self.criar_fixtures([resposta_fixture("https://api.exemplo.invalido/x", arquivo=arquivo)])
                if nome == "laco":
                    (pasta / "laco.json").symlink_to(pasta / "laco2.json")
                    (pasta / "laco2.json").symlink_to(pasta / "laco.json")
                with self.assertRaises(http_util.ErroConfiguracao):
                    http_util.validar_pasta_de_fixtures(pasta)

    def test_arquivo_existente_na_pasta_passa(self):
        pasta = self.criar_fixtures([resposta_fixture("https://api.exemplo.invalido/x", arquivo="resposta.json")])
        (pasta / "resposta.json").write_text(json.dumps({"ok": True}), encoding="utf-8")
        self.assertEqual(http_util.validar_pasta_de_fixtures(pasta), pasta.resolve())


class TesteCongelarIgnoraMedicaoOffline(BaseDescoberta):
    def test_medir_com_fixtures_nao_apaga_o_aviso_de_medicao(self):
        cenario = CenarioFalso(tokens_padrao())
        self.assertEqual(self.rodar(cenario, "tudo", "--medir")[0], 0)
        codigo, saida = self.rodar(cenario, "congelar")
        self.assertEqual(codigo, 4, saida)
        self.assertIn(AVISO_SEM_MEDICAO, saida)
        self.definir_agora("2026-12-08T12:00:00Z")
        self.assertEqual(self.rodar(cenario, "tudo", "--medir", como_run_real=True)[0], 0)
        codigo, saida = self.rodar(cenario, "congelar")
        self.assertEqual(codigo, 4, saida)
        self.assertNotIn(AVISO_SEM_MEDICAO, saida)

    def test_medicao_parcial_nao_conta(self):
        cenario = CenarioFalso(tokens_padrao())
        self.assertEqual(self.rodar(cenario, "coletar", "--medir", como_run_real=True)[0], 0)
        codigo, saida = self.rodar(cenario, "congelar")
        self.assertEqual(codigo, 4, saida)
        self.assertIn(AVISO_SEM_MEDICAO, saida)


class TesteLinguagemVariacoes(CasoComDados):
    def test_controles_que_somem_na_tela_nao_escondem_palavra_proibida(self):
        for texto in ("com\x1fprar agora", "com\rprar", "com\x85prar", "ven\x0bder", "garan\x1ctido"):
            with self.subTest(texto=repr(texto)):
                self.assertTrue(linguagem.ocorrencias_proibidas(texto), repr(texto))

    def test_variacoes_de_alvo_e_invisiveis_sao_pegas(self):
        for texto in ("alvo de market-cap", "alvo de market‑cap", "alvo de market cap", "preço​alvo", "com​prar agora", "FDV️ alvo"):
            with self.subTest(texto=texto):
                self.assertTrue(linguagem.ocorrencias_proibidas(texto), texto)

    def test_evento_alvo_e_chave_interna_continuam_permitidos(self):
        for texto in ("probabilidade p do evento-alvo", "preco_alvo", "evento‑alvo"):
            with self.subTest(texto=texto):
                self.assertEqual(linguagem.ocorrencias_proibidas(texto), [], texto)
