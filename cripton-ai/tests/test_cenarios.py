from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from apoio import CasoComDados, carregar_fixture, resposta_fixture

import cenarios
import comum
import http_util
import linguagem

HOST = "api.frankfurter.dev"
FICHA_ID = "20261207T120000Z-arbitrum-45d9831d"
AS_OF = "2026-12-07T12:00:00Z"
FONTE = "https://exemplo.invalido/fonte"


def v(numero, url=FONTE, instante="2026-12-07T11:59:00Z"):
    return comum.valor(numero, url, instante)


def url_cambio(data):
    return f"https://api.frankfurter.dev/v1/{data}?base=USD&symbols=BRL"


def entrada_base(**alteracoes):
    entrada = {
        "as_of": AS_OF,
        "preco_usd": v(0.5),
        "oferta_circulante": v(1_000_000),
        "oferta_total": v(10_000_000),
        "oferta_maxima": comum.sem_dado("max_supply nulo"),
        "maior_par": {"liquidez_conservadora_usd": v(200_000), "versao": "v2"},
        "ordem_usd": v(1000, "arquivo:data/config/investidor.json"),
        "custos": {"taxa_negociacao_pct": 0.3, "spread_pct": 0.2},
        "cambio": {
            "usd_brl": v(5.0, url_cambio("2026-12-07")),
            "data_pedida": "2026-12-07",
            "data_efetiva": "2026-12-07",
            "source_url": url_cambio("2026-12-07"),
            "observed_at": "2026-12-07T11:59:30Z",
        },
        "multiplos": [2, 5, 10],
        "taxas_base": {},
        "oferta_futura": None,
    }
    entrada.update(alteracoes)
    return entrada


def todo_texto(obj):
    return json.dumps(obj, ensure_ascii=False)


class TesteCapitalizacao(CasoComDados):
    def test_fdv_sem_max_supply_usa_total_com_rotulo(self):
        resultado = cenarios.capitalizacao(v(0.5), v(1_000_000), v(10_000_000), comum.sem_dado("sem max"))
        self.assertEqual(resultado["base_fdv"], "oferta_total (sem max_supply)")
        self.assertAlmostEqual(resultado["fdv"]["valor"], 5_000_000)
        self.assertAlmostEqual(resultado["market_cap"]["valor"], 500_000)
        self.assertTrue(resultado["fdv"]["source_url"])
        self.assertTrue(resultado["fdv"]["observed_at"])

    def test_fdv_com_max_supply_prefere_oferta_maxima(self):
        resultado = cenarios.capitalizacao(v(0.5), v(1_000_000), v(10_000_000), v(20_000_000))
        self.assertEqual(resultado["base_fdv"], "oferta_maxima")
        self.assertAlmostEqual(resultado["fdv"]["valor"], 10_000_000)

    def test_sem_oferta_alguma_fdv_e_sem_dado_nunca_zero(self):
        resultado = cenarios.capitalizacao(v(0.5), v(1_000_000), comum.sem_dado("x"), None)
        self.assertTrue(comum.eh_sem_dado(resultado["fdv"]))
        self.assertTrue(comum.eh_sem_dado(resultado["base_fdv"]))
        self.assertIsNone(resultado["fdv"]["valor"])

    def test_oferta_circulante_zero_ou_ausente_nao_vira_market_cap_zero(self):
        for circulante in (v(0), comum.sem_dado("x"), None):
            resultado = cenarios.capitalizacao(v(0.5), circulante, v(10), v(10))
            self.assertTrue(comum.eh_sem_dado(resultado["market_cap"]))

    def test_capitalizacao_com_oferta_futura(self):
        resultado = cenarios.capitalizacao(v(0.5), v(1_000_000), v(10_000_000), None, v(4_000_000))
        self.assertAlmostEqual(resultado["market_cap_oferta_futura"]["valor"], 2_000_000)

    def test_sem_oferta_futura_informada_e_sem_dado(self):
        resultado = cenarios.capitalizacao(v(0.5), v(1_000_000), v(10_000_000), None)
        self.assertTrue(comum.eh_sem_dado(resultado["market_cap_oferta_futura"]))


class TesteSlippage(CasoComDados):
    def test_produto_constante_v2_valor_esperado(self):
        resultado = cenarios.slippage(1000, 100_000, "v2", 0.3)
        esperado = 100.0 * 997.0 / (50_000.0 + 997.0)
        self.assertEqual(resultado["metodo"], cenarios.METODO_V2)
        self.assertAlmostEqual(resultado["impacto_pct"]["valor"], esperado, places=6)
        self.assertGreater(resultado["perda_total_pct"]["valor"], resultado["impacto_pct"]["valor"])

    def test_pool_concentrada_usa_aproximacao_rotulada(self):
        for versao in ("v3", "v4", None):
            resultado = cenarios.slippage(1000, 100_000, versao)
            self.assertEqual(resultado["metodo"], cenarios.METODO_CONCENTRADA)
            self.assertIsNotNone(resultado["impacto_pct"]["valor"])

    def test_ordem_maior_tem_impacto_maior_e_liquidez_maior_tem_impacto_menor(self):
        pequeno = cenarios.slippage(1000, 100_000, "v2")["impacto_pct"]["valor"]
        grande = cenarios.slippage(10_000, 100_000, "v2")["impacto_pct"]["valor"]
        profundo = cenarios.slippage(1000, 1_000_000, "v2")["impacto_pct"]["valor"]
        self.assertGreater(grande, pequeno)
        self.assertLess(profundo, pequeno)

    def test_liquidez_ausente_e_sem_dado_e_nunca_zero(self):
        for liquidez in (None, comum.sem_dado("sem liquidez"), v(0)):
            resultado = cenarios.slippage(1000, liquidez, "v2")
            self.assertTrue(comum.eh_sem_dado(resultado["impacto_pct"]))
            self.assertIsNone(resultado["impacto_pct"]["valor"])
            self.assertTrue(comum.eh_sem_dado(resultado["perda_total_pct"]))

    def test_taxa_de_pool_invalida_e_recusada(self):
        with self.assertRaises(ValueError):
            cenarios.slippage(1000, 100_000, "v2", 100)


class TesteCambio(CasoComDados):
    def _cliente(self, respostas):
        pasta = self.criar_fixtures(respostas)
        return http_util.Cliente(offline=True, fixtures=pasta, hosts_permitidos={HOST})

    def test_dia_util_guarda_as_duas_datas_iguais(self):
        cliente = self._cliente([resposta_fixture(url_cambio("2026-12-07"), carregar_fixture("cenarios", "cambio_dia_util.json"))])
        resultado = cenarios.cambio(cliente, "2026-12-07")
        self.assertEqual(resultado["data_pedida"], "2026-12-07")
        self.assertEqual(resultado["data_efetiva"], "2026-12-07")
        self.assertAlmostEqual(resultado["usd_brl"]["valor"], 5.4)

    def test_fim_de_semana_devolve_dia_util_anterior_e_guarda_pedida_e_efetiva(self):
        cliente = self._cliente([resposta_fixture(url_cambio("2026-12-06"), carregar_fixture("cenarios", "cambio_fim_de_semana.json"))])
        resultado = cenarios.cambio(cliente, "2026-12-06")
        self.assertEqual(resultado["data_pedida"], "2026-12-06")
        self.assertEqual(resultado["data_efetiva"], "2026-12-04")
        self.assertNotEqual(resultado["data_pedida"], resultado["data_efetiva"])
        self.assertEqual(resultado["usd_brl"]["source_url"], url_cambio("2026-12-06"))
        self.assertTrue(resultado["usd_brl"]["observed_at"])

    def test_data_efetiva_posterior_a_pedida_vira_sem_dado(self):
        cliente = self._cliente([resposta_fixture(url_cambio("2026-12-07"), carregar_fixture("cenarios", "cambio_data_futura.json"))])
        resultado = cenarios.cambio(cliente, "2026-12-07")
        self.assertTrue(comum.eh_sem_dado(resultado["usd_brl"]))

    def test_falha_de_rede_ou_fixture_ausente_vira_sem_dado(self):
        cliente = self._cliente([])
        resultado = cenarios.cambio(cliente, "2026-12-07")
        self.assertTrue(comum.eh_sem_dado(resultado["usd_brl"]))
        self.assertIsNone(resultado["usd_brl"]["valor"])

    def test_resposta_sem_taxa_vira_sem_dado(self):
        cliente = self._cliente([resposta_fixture(url_cambio("2026-12-07"), {"date": "2026-12-07", "rates": {}})])
        self.assertTrue(comum.eh_sem_dado(cenarios.cambio(cliente, "2026-12-07")["usd_brl"]))

    def test_data_invalida_e_recusada_sem_chamada(self):
        cliente = self._cliente([])
        for data in ("amanha", "2026-13-45", "2026-12-07/../x", ""):
            with self.assertRaises(ValueError):
                cenarios.cambio(cliente, data)
        self.assertEqual(cliente.hosts_usados(), [])

    def test_host_do_cambio_e_o_unico_usado(self):
        cliente = self._cliente([resposta_fixture(url_cambio("2026-12-07"), carregar_fixture("cenarios", "cambio_dia_util.json"))])
        cenarios.cambio(cliente, "2026-12-07")
        self.assertEqual(set(cliente.hosts_usados()), {HOST})


class TesteCalcular(CasoComDados):
    def test_linhas_trazem_bruto_apos_custos_e_ir_nao_calculado(self):
        saida = cenarios.calcular(entrada_base())
        self.assertEqual([linha["multiplo"] for linha in saida["linhas"]], [2, 5, 10])
        for linha in saida["linhas"]:
            self.assertEqual(linha["apos_ir"], "não calculado")
            self.assertAlmostEqual(linha["bruto_usd"]["valor"], 1000 * linha["multiplo"])
            self.assertLess(linha["apos_custos_usd"]["valor"], linha["bruto_usd"]["valor"])
            self.assertGreater(linha["apos_custos_usd"]["valor"], 0)

    def test_ordem_e_slippage_presentes_na_saida(self):
        saida = cenarios.calcular(entrada_base())
        self.assertEqual(saida["ordem_usd"]["valor"], 1000)
        self.assertIsNotNone(saida["slippage_entrada"]["impacto_pct"]["valor"])
        self.assertIsNotNone(saida["slippage_saida"]["impacto_pct"]["valor"])
        self.assertIn("metodo", saida["slippage_entrada"])

    def test_liquido_considera_custos_na_ida_e_na_volta(self):
        saida = cenarios.calcular(entrada_base(multiplos=[2]))
        linha = saida["linhas"][0]
        liquido = linha["apos_custos_usd"]["valor"]
        so_fatores_fixos = 2000 * ((1 - 0.003) * (1 - 0.002)) ** 2
        self.assertLess(liquido, so_fatores_fixos)

    def test_custos_maiores_reduzem_o_liquido(self):
        barato = cenarios.calcular(entrada_base(multiplos=[5]))["linhas"][0]["apos_custos_usd"]["valor"]
        caro = cenarios.calcular(entrada_base(multiplos=[5], custos={"taxa_negociacao_pct": 2.0, "spread_pct": 2.0}))["linhas"][0]["apos_custos_usd"]["valor"]
        self.assertLess(caro, barato)

    def test_brl_usa_o_cambio_e_guarda_as_datas(self):
        saida = cenarios.calcular(entrada_base(multiplos=[2]))
        linha = saida["linhas"][0]
        self.assertAlmostEqual(linha["bruto_brl"]["valor"], linha["bruto_usd"]["valor"] * 5.0)
        self.assertAlmostEqual(linha["apos_custos_brl"]["valor"], linha["apos_custos_usd"]["valor"] * 5.0)
        self.assertEqual(saida["cambio"]["data_pedida"], "2026-12-07")
        self.assertEqual(saida["cambio"]["data_efetiva"], "2026-12-07")

    def test_sem_cambio_brl_e_sem_dado_e_usd_permanece(self):
        saida = cenarios.calcular(entrada_base(cambio=None, multiplos=[2]))
        linha = saida["linhas"][0]
        self.assertTrue(comum.eh_sem_dado(linha["bruto_brl"]))
        self.assertTrue(comum.eh_sem_dado(linha["apos_custos_brl"]))
        self.assertIsNotNone(linha["apos_custos_usd"]["valor"])
        self.assertIsNone(saida["cambio"])

    def test_alvos_de_preco_capitalizacao_e_fdv_escalam_com_o_multiplo(self):
        saida = cenarios.calcular(entrada_base(multiplos=[10]))
        linha = saida["linhas"][0]
        self.assertAlmostEqual(linha["preco_alvo"]["valor"], 5.0)
        self.assertAlmostEqual(linha["market_cap_alvo"]["valor"], 5_000_000)
        self.assertAlmostEqual(linha["fdv_alvo"]["valor"], 50_000_000)
        self.assertEqual(saida["capitalizacao"]["base_fdv"], "oferta_total (sem max_supply)")

    def test_rotulos_e_resumo_nao_falam_em_alvo(self):
        saida = cenarios.calcular(entrada_base(multiplos=[2, 10]))
        textos = list(saida["rotulos"]) + [cenarios.resumir(saida)]
        for texto in textos:
            with self.subTest(texto=texto[:40]):
                self.assertNotIn("alvo", texto.lower())
                self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])

    def test_oferta_futura_com_fonte_entra_no_calculo(self):
        oferta = {"valor": 4_000_000, "fonte": "https://exemplo.invalido/desbloqueio", "available_at": "2026-11-01T00:00:00Z"}
        saida = cenarios.calcular(entrada_base(oferta_futura=oferta, multiplos=[2]))
        self.assertAlmostEqual(saida["capitalizacao"]["market_cap_oferta_futura"]["valor"], 2_000_000)
        self.assertAlmostEqual(saida["linhas"][0]["market_cap_alvo_oferta_futura"]["valor"], 4_000_000)
        self.assertEqual(saida["capitalizacao"]["market_cap_oferta_futura"]["source_url"], FONTE)

    def test_50x_e_100x_ficam_ocultos_sem_taxa_base(self):
        saida = cenarios.calcular(entrada_base(multiplos=[2, 10, 50, 100]))
        self.assertEqual([linha["multiplo"] for linha in saida["linhas"]], [2, 10])
        self.assertEqual({oculto["multiplo"] for oculto in saida["ocultos"]}, {50, 100})
        for linha in saida["linhas"]:
            self.assertEqual(linha["taxa_base"], "taxa-base não disponível")

    def test_50x_aparece_so_com_taxa_base_com_fonte(self):
        taxas = {"50": {"fracao": 0.01, "fonte": "https://exemplo.invalido/taxa", "available_at": "2026-06-01T00:00:00Z"}}
        saida = cenarios.calcular(entrada_base(multiplos=[50, 100], taxas_base=taxas))
        self.assertEqual([linha["multiplo"] for linha in saida["linhas"]], [50])
        self.assertEqual(saida["linhas"][0]["taxa_base"]["fonte"], "https://exemplo.invalido/taxa")
        self.assertEqual([oculto["multiplo"] for oculto in saida["ocultos"]], [100])

    def test_taxa_base_sem_fonte_ou_com_fonte_invalida_nao_libera_o_multiplo(self):
        for item in (
            {"fracao": 0.01, "available_at": "2026-06-01T00:00:00Z"},
            {"fracao": 0.01, "fonte": "", "available_at": "2026-06-01T00:00:00Z"},
            {"fracao": 0.01, "fonte": "file:///etc/passwd", "available_at": "2026-06-01T00:00:00Z"},
            {"fracao": 7, "fonte": FONTE, "available_at": "2026-06-01T00:00:00Z"},
        ):
            saida = cenarios.calcular(entrada_base(multiplos=[50], taxas_base={"50": item}))
            self.assertEqual(saida["linhas"], [], item)
            self.assertEqual(len(saida["ocultos"]), 1)

    def test_fronteira_temporal_descarta_entradas_posteriores_ao_as_of(self):
        taxas = {
            "50": {"fracao": 0.01, "fonte": FONTE, "available_at": "2026-12-08T00:00:00Z"},
            "2": {"fracao": 0.4, "fonte": FONTE, "available_at": "2026-01-01T00:00:00Z"},
        }
        oferta = {"valor": 4_000_000, "fonte": FONTE, "available_at": "2027-01-01T00:00:00Z"}
        saida = cenarios.calcular(entrada_base(multiplos=[2, 50], taxas_base=taxas, oferta_futura=oferta))
        descartados = {item["campo"] for item in saida["fronteira_temporal"]["descartadas"]}
        self.assertEqual(descartados, {"taxas_base.50", "oferta_futura"})
        self.assertEqual([linha["multiplo"] for linha in saida["linhas"]], [2])
        self.assertTrue(comum.eh_sem_dado(saida["capitalizacao"]["market_cap_oferta_futura"]))
        self.assertEqual(saida["fronteira_temporal"]["as_of"], AS_OF)
        self.assertIn(50, [oculto["multiplo"] for oculto in saida["ocultos"]])

    def test_available_at_ausente_ou_invalido_e_descartado(self):
        taxas = {"50": {"fracao": 0.01, "fonte": FONTE}, "100": {"fracao": 0.01, "fonte": FONTE, "available_at": "ontem"}}
        saida = cenarios.calcular(entrada_base(multiplos=[50, 100], taxas_base=taxas))
        self.assertEqual(saida["linhas"], [])
        self.assertEqual(len(saida["fronteira_temporal"]["descartadas"]), 2)

    def test_cambio_com_data_efetiva_posterior_ao_as_of_e_descartado(self):
        cambio = {
            "usd_brl": v(5.5, url_cambio("2026-12-07")),
            "data_pedida": "2026-12-07",
            "data_efetiva": "2026-12-09",
            "source_url": url_cambio("2026-12-07"),
            "observed_at": "2026-12-07T11:59:30Z",
        }
        saida = cenarios.calcular(entrada_base(cambio=cambio, multiplos=[2]))
        self.assertIsNone(saida["cambio"])
        self.assertTrue(comum.eh_sem_dado(saida["linhas"][0]["bruto_brl"]))
        self.assertEqual([item["campo"] for item in saida["fronteira_temporal"]["descartadas"]], ["cambio"])

    def test_dado_futuro_nao_altera_o_resultado_retrospectivo(self):
        taxas_futuras = {"50": {"fracao": 0.9, "fonte": FONTE, "available_at": "2030-01-01T00:00:00Z"}}
        sem_futuro = cenarios.calcular(entrada_base(multiplos=[2, 50]))
        com_futuro = cenarios.calcular(entrada_base(multiplos=[2, 50], taxas_base=taxas_futuras))
        self.assertEqual(sem_futuro["linhas"], com_futuro["linhas"])

    def test_sem_liquidez_o_liquido_e_sem_dado_e_nunca_zero(self):
        entrada = entrada_base(maior_par={"liquidez_conservadora_usd": comum.sem_dado("sem liquidez"), "versao": "v2"}, multiplos=[2])
        saida = cenarios.calcular(entrada)
        linha = saida["linhas"][0]
        self.assertTrue(comum.eh_sem_dado(linha["apos_custos_usd"]))
        self.assertTrue(comum.eh_sem_dado(saida["slippage_entrada"]["impacto_pct"]))
        self.assertIsNotNone(linha["bruto_usd"]["valor"])

    def test_custos_ausentes_deixam_o_liquido_sem_dado(self):
        saida = cenarios.calcular(entrada_base(custos={}, multiplos=[2]))
        self.assertTrue(comum.eh_sem_dado(saida["linhas"][0]["apos_custos_usd"]))

    def test_sem_preco_os_alvos_sao_sem_dado(self):
        saida = cenarios.calcular(entrada_base(preco_usd=comum.sem_dado("sem preço"), multiplos=[2]))
        linha = saida["linhas"][0]
        self.assertTrue(comum.eh_sem_dado(linha["preco_alvo"]))
        self.assertTrue(comum.eh_sem_dado(linha["market_cap_alvo"]))

    def test_ordem_ausente_ou_zero_e_recusada(self):
        for ordem in (None, comum.sem_dado("sem D5"), v(0), v(-5)):
            with self.assertRaises(cenarios.ErroOrdemAusente):
                cenarios.calcular(entrada_base(ordem_usd=ordem))

    def test_multiplos_invalidos_sao_recusados(self):
        for multiplos in ([], [0], [-2], ["abc"], list(range(1, 40))):
            with self.assertRaises(ValueError):
                cenarios.calcular(entrada_base(multiplos=multiplos))

    def test_as_of_invalido_e_recusado(self):
        with self.assertRaises(ValueError):
            cenarios.calcular(entrada_base(as_of="depois de amanhã"))

    def test_toda_saida_numerica_tem_fonte_e_data_ou_e_sem_dado(self):
        saida = cenarios.calcular(entrada_base(multiplos=[2, 5]))

        def conferir(obj, caminho="saida"):
            if isinstance(obj, dict):
                if "valor" in obj and isinstance(obj["valor"], (int, float)) and not isinstance(obj["valor"], bool):
                    self.assertTrue(obj.get("source_url"), caminho)
                    self.assertTrue(obj.get("observed_at"), caminho)
                for chave, filho in obj.items():
                    conferir(filho, f"{caminho}.{chave}")
            elif isinstance(obj, list):
                for indice, filho in enumerate(obj):
                    conferir(filho, f"{caminho}[{indice}]")

        conferir(saida)

    def test_determinismo_byte_a_byte(self):
        primeira = comum.json_canonico(cenarios.calcular(entrada_base(multiplos=[10, 2, 5, 2])))
        segunda = comum.json_canonico(cenarios.calcular(entrada_base(multiplos=[2, 5, 10])))
        self.assertEqual(primeira, segunda)

    def test_saida_sem_vocabulario_proibido(self):
        saida = cenarios.calcular(entrada_base(multiplos=[2, 5, 10, 50]))
        texto = todo_texto(saida) + cenarios.resumir(saida)
        self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])


class TesteCli(CasoComDados):
    def _gravar_snapshot(self, ficha_id=FICHA_ID):
        snapshot = carregar_fixture("cenarios", "snapshot_sintetico.json")
        snapshot["ficha_id"] = ficha_id
        comum.gravar_json(comum.caminho_dados("fichas", ficha_id, "snapshot.json"), snapshot)

    def _gravar_investidor(self, **extras):
        investidor = {
            "ordem_referencia_usd": 1000.0,
            "limite_perda_pct": 30,
            "periodo_espera_horas": 24,
            "custos": {"taxa_negociacao_pct": 0.3, "spread_pct": 0.2},
            "registrado_em": "2026-12-01T00:00:00Z",
        }
        investidor.update(extras)
        comum.gravar_json(comum.caminho_dados("config", "investidor.json"), investidor)

    def _preparar_cambio_offline(self, respostas):
        pasta = self.criar_fixtures(respostas)
        os.environ["CRIPTON_OFFLINE"] = "1"
        os.environ["CRIPTON_FIXTURES"] = str(pasta)

    def _executar(self, argv):
        saida, erro = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro):
            codigo = cenarios.main(argv)
        return codigo, saida.getvalue(), erro.getvalue()

    def test_help_encerra_com_zero(self):
        for argv in (["--help"], ["calcular", "--help"], ["cambio", "--help"]):
            with contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) as contexto:
                    cenarios.main(argv)
            self.assertEqual(contexto.exception.code, 0)

    def test_sem_d5_sai_com_codigo_4_e_nao_grava(self):
        self._gravar_snapshot()
        codigo, _, erro = self._executar(["calcular", "--ficha", FICHA_ID, "--sem-cambio"])
        self.assertEqual(codigo, 4)
        self.assertIn("D5 ausente", erro)
        self.assertFalse((self.dados / "fichas" / FICHA_ID / "cenarios.json").exists())

    def test_ficha_inexistente_ou_id_invalido_sai_com_codigo_2(self):
        self._gravar_investidor()
        self.assertEqual(self._executar(["calcular", "--ficha", FICHA_ID, "--sem-cambio"])[0], 2)
        self.assertEqual(self._executar(["calcular", "--ficha", "../../etc", "--sem-cambio"])[0], 2)

    def test_calcular_grava_cenarios_com_cambio_datado(self):
        self._gravar_snapshot()
        self._gravar_investidor()
        self._preparar_cambio_offline([resposta_fixture(url_cambio("2026-12-07"), carregar_fixture("cenarios", "cambio_dia_util.json"))])
        codigo, saida, _ = self._executar(["calcular", "--ficha", FICHA_ID])
        self.assertEqual(codigo, 0, saida)
        gravado = comum.ler_json(self.dados / "fichas" / FICHA_ID / "cenarios.json")
        self.assertEqual(gravado["ordem_usd"]["valor"], 1000.0)
        self.assertEqual(gravado["cambio"]["data_pedida"], "2026-12-07")
        self.assertEqual(gravado["cambio"]["data_efetiva"], "2026-12-07")
        self.assertEqual([linha["multiplo"] for linha in gravado["linhas"]], [2, 5, 10])
        self.assertIsNotNone(gravado["slippage_entrada"]["impacto_pct"]["valor"])
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
        self.assertIn("após IR: não calculado", saida)

    def test_calcular_sem_taxa_base_nao_mostra_50x_nem_100x(self):
        self._gravar_snapshot()
        self._gravar_investidor()
        codigo, saida, _ = self._executar(["calcular", "--ficha", FICHA_ID, "--sem-cambio", "--multiplos", "2,50,100"])
        self.assertEqual(codigo, 0)
        gravado = comum.ler_json(self.dados / "fichas" / FICHA_ID / "cenarios.json")
        self.assertEqual([linha["multiplo"] for linha in gravado["linhas"]], [2])
        self.assertEqual({oculto["multiplo"] for oculto in gravado["ocultos"]}, {50, 100})
        self.assertIn("50x oculto", saida)

    def test_taxas_base_de_arquivo_com_fonte_liberam_50x(self):
        self._gravar_snapshot()
        self._gravar_investidor()
        arquivo = self.dados / "taxas.json"
        arquivo.write_text(json.dumps({"50": {"fracao": 0.01, "fonte": "https://exemplo.invalido/taxa", "available_at": "2026-06-01T00:00:00Z"}}), encoding="utf-8")
        codigo, _, _ = self._executar(["calcular", "--ficha", FICHA_ID, "--sem-cambio", "--multiplos", "2,50,100", "--taxas-base", str(arquivo)])
        self.assertEqual(codigo, 0)
        gravado = comum.ler_json(self.dados / "fichas" / FICHA_ID / "cenarios.json")
        self.assertEqual([linha["multiplo"] for linha in gravado["linhas"]], [2, 50])
        self.assertEqual([oculto["multiplo"] for oculto in gravado["ocultos"]], [100])

    def test_oferta_futura_exige_fonte_e_data(self):
        self._gravar_snapshot()
        self._gravar_investidor()
        codigo, _, _ = self._executar(["calcular", "--ficha", FICHA_ID, "--sem-cambio", "--oferta-futura", "4000000"])
        self.assertEqual(codigo, 2)
        codigo, _, _ = self._executar(
            ["calcular", "--ficha", FICHA_ID, "--sem-cambio", "--oferta-futura", "4000000", "--fonte-oferta", "https://exemplo.invalido/d", "--oferta-disponivel-em", "2026-11-01"]
        )
        self.assertEqual(codigo, 0)
        gravado = comum.ler_json(self.dados / "fichas" / FICHA_ID / "cenarios.json")
        self.assertAlmostEqual(gravado["capitalizacao"]["market_cap_oferta_futura"]["valor"], 2_000_000)

    def test_oferta_futura_com_disponibilidade_posterior_e_descartada(self):
        self._gravar_snapshot()
        self._gravar_investidor()
        codigo, _, _ = self._executar(
            ["calcular", "--ficha", FICHA_ID, "--sem-cambio", "--oferta-futura", "4000000", "--fonte-oferta", "https://exemplo.invalido/d", "--oferta-disponivel-em", "2027-03-01"]
        )
        self.assertEqual(codigo, 0)
        gravado = comum.ler_json(self.dados / "fichas" / FICHA_ID / "cenarios.json")
        self.assertTrue(comum.eh_sem_dado(gravado["capitalizacao"]["market_cap_oferta_futura"]))
        self.assertEqual([item["campo"] for item in gravado["fronteira_temporal"]["descartadas"]], ["oferta_futura"])

    def test_multiplos_invalidos_saem_com_codigo_2(self):
        self._gravar_snapshot()
        self._gravar_investidor()
        for texto in ("abc", "0", "-3", "2,,x"):
            self.assertEqual(self._executar(["calcular", "--ficha", FICHA_ID, "--sem-cambio", "--multiplos", texto])[0], 2, texto)

    def test_sem_cambio_nao_faz_nenhuma_chamada_de_rede(self):
        self._gravar_snapshot()
        self._gravar_investidor()
        with mock.patch.object(http_util.Cliente, "do_ambiente", side_effect=AssertionError("rede")):
            codigo, _, _ = self._executar(["calcular", "--ficha", FICHA_ID, "--sem-cambio"])
        self.assertEqual(codigo, 0)
        gravado = comum.ler_json(self.dados / "fichas" / FICHA_ID / "cenarios.json")
        self.assertIsNone(gravado["cambio"])

    def test_cambio_indisponivel_nao_impede_os_cenarios_em_usd(self):
        self._gravar_snapshot()
        self._gravar_investidor()
        self._preparar_cambio_offline([])
        codigo, _, _ = self._executar(["calcular", "--ficha", FICHA_ID])
        self.assertEqual(codigo, 0)
        gravado = comum.ler_json(self.dados / "fichas" / FICHA_ID / "cenarios.json")
        linha = gravado["linhas"][0]
        self.assertIsNotNone(linha["apos_custos_usd"]["valor"])
        self.assertTrue(comum.eh_sem_dado(linha["bruto_brl"]))

    def test_comando_cambio_fim_de_semana_mostra_as_duas_datas(self):
        self._preparar_cambio_offline([resposta_fixture(url_cambio("2026-12-06"), carregar_fixture("cenarios", "cambio_fim_de_semana.json"))])
        codigo, saida, _ = self._executar(["cambio", "--data", "2026-12-06"])
        self.assertEqual(codigo, 0)
        self.assertIn("2026-12-06", saida)
        self.assertIn("2026-12-04", saida)

    def test_comando_cambio_data_invalida_sai_com_codigo_2(self):
        self.assertEqual(self._executar(["cambio", "--data", "07/12/2026"])[0], 2)

    def test_comando_cambio_json(self):
        self._preparar_cambio_offline([resposta_fixture(url_cambio("2026-12-07"), carregar_fixture("cenarios", "cambio_dia_util.json"))])
        codigo, saida, _ = self._executar(["cambio", "--data", "2026-12-07", "--json"])
        self.assertEqual(codigo, 0)
        self.assertEqual(json.loads(saida)["data_efetiva"], "2026-12-07")

    def test_cenarios_so_escreve_dentro_de_data(self):
        exclusiva = self.isolar_dados_em_pasta_exclusiva()
        self._gravar_snapshot()
        self._gravar_investidor()
        antes = set(exclusiva.iterdir())
        with mock.patch.object(tempfile, "tempdir", str(exclusiva)):
            self._executar(["calcular", "--ficha", FICHA_ID, "--sem-cambio"])
        depois = set(exclusiva.iterdir())
        self.assertEqual(antes, depois)


if __name__ == "__main__":
    unittest.main()
