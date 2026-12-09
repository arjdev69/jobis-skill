from __future__ import annotations

import copy
import io
import json
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout
from typing import Any, Dict, List, Optional

from apoio import CasoComDados, carregar_fixture, resposta_fixture

import comum
import fundamentos
import http_util
import linguagem
import protocolo as modulo_protocolo
import quarentena
import universo


def endereco(par: str) -> str:
    return "0x" + par * 20


def protocolo_teste() -> Dict[str, Any]:
    dados, _sha = modulo_protocolo.carregar()
    dados = copy.deepcopy(dados)
    dados["universo"]["coingecko_per_page"] = 10
    dados["universo"]["coingecko_pagina_max"] = 5
    dados["universo"]["dexscreener_lote"] = 4
    dados["universo"]["categorias_excluidas"] = ["stablecoins", "wrapped-tokens", "categoria-inexistente"]
    return dados


def fixture_universo(nome: str) -> Any:
    return carregar_fixture("descoberta", "universo", nome)


def fixture_sinal(nome: str) -> Any:
    return carregar_fixture("descoberta", "sinal", nome)


def respostas_markets(protocolo: Dict[str, Any]) -> List[Dict[str, Any]]:
    por_pagina = protocolo["universo"]["coingecko_per_page"]
    return [
        resposta_fixture(universo.url_markets(1, por_pagina), fixture_universo("markets_p1.json")),
        resposta_fixture(universo.url_markets(2, por_pagina), fixture_universo("markets_p2.json")),
        resposta_fixture(universo.url_markets(3, por_pagina), fixture_universo("markets_p3.json")),
        resposta_fixture(universo.url_markets(4, por_pagina), fixture_universo("markets_p4_amostra.json")),
    ]


def respostas_coins_list() -> List[Dict[str, Any]]:
    return [resposta_fixture(universo.URL_COINS_LIST, fixture_universo("coins_list.json"))]


def respostas_categorias(protocolo: Dict[str, Any]) -> List[Dict[str, Any]]:
    por_pagina = protocolo["universo"]["coingecko_per_page"]
    return [
        resposta_fixture(universo.URL_CATEGORIAS_LISTA, fixture_universo("categorias_lista.json")),
        resposta_fixture(universo.url_markets(1, por_pagina, "stablecoins"), fixture_universo("categoria_stablecoins_p1.json")),
        resposta_fixture(universo.url_markets(1, por_pagina, "wrapped-tokens"), fixture_universo("categoria_wrapped-tokens_p1.json")),
    ]


def respostas_defillama() -> List[Dict[str, Any]]:
    return [
        resposta_fixture(fundamentos.URL_PROTOCOLOS, fixture_sinal("llama_protocols.json")),
        resposta_fixture(fundamentos.URL_LITE, fixture_sinal("llama_lite.json")),
        resposta_fixture(fundamentos.URL_TAXAS, fixture_sinal("llama_taxas.json")),
        resposta_fixture(fundamentos.URL_RECEITA, fixture_sinal("llama_receita.json")),
        resposta_fixture(fundamentos.URL_HACKS, fixture_sinal("llama_hacks.json")),
    ]


URL_ARBITRUM_LOTE1 = universo.url_dex_tokens("arbitrum", [endereco("12"), endereco("13"), endereco("14"), endereco("15")])
URL_ARBITRUM_LOTE2 = universo.url_dex_tokens("arbitrum", [endereco("a1"), endereco("e1")])
URL_ETHEREUM = universo.url_dex_tokens("ethereum", [endereco("17"), endereco("a2"), endereco("d1")])
URL_BASE = universo.url_dex_tokens("base", [endereco("16"), endereco("b1"), endereco("f1")])
URL_BSC = universo.url_dex_tokens("bsc", [endereco("c1")])
URL_FRONTEIRA = universo.url_dex_token_pairs("arbitrum", endereco("14"))


def respostas_dex(sem: Optional[List[str]] = None, substituir: Optional[Dict[str, Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    respostas = {
        URL_ARBITRUM_LOTE1: resposta_fixture(URL_ARBITRUM_LOTE1, fixture_universo("dex_tokens_arbitrum_lote1.json")),
        URL_ARBITRUM_LOTE2: resposta_fixture(URL_ARBITRUM_LOTE2, fixture_universo("dex_tokens_arbitrum_lote2.json")),
        URL_ETHEREUM: resposta_fixture(URL_ETHEREUM, fixture_universo("dex_tokens_ethereum.json")),
        URL_BASE: resposta_fixture(URL_BASE, fixture_universo("dex_tokens_base.json")),
        URL_BSC: resposta_fixture(URL_BSC, fixture_universo("dex_tokens_bsc.json")),
        URL_FRONTEIRA: resposta_fixture(URL_FRONTEIRA, fixture_universo("dex_token_pairs_fronteira.json")),
    }
    for url in sem or []:
        respostas.pop(url, None)
    respostas.update(substituir or {})
    return list(respostas.values())


def todas_as_respostas(protocolo: Dict[str, Any], **opcoes: Any) -> List[Dict[str, Any]]:
    return (
        respostas_markets(protocolo)
        + respostas_coins_list()
        + respostas_categorias(protocolo)
        + respostas_defillama()
        + respostas_dex(**opcoes)
    )


def novo_cliente(caso: CasoComDados, respostas: List[Dict[str, Any]]) -> http_util.Cliente:
    pasta = caso.criar_fixtures(respostas)
    return http_util.Cliente(offline=True, fixtures=pasta, hosts_permitidos=http_util.HOSTS_DESCOBERTA)


def montar_universo(caso: CasoComDados, ordem_referencia_usd: Optional[float] = None, **opcoes: Any) -> Dict[str, Any]:
    protocolo = protocolo_teste()
    cliente = novo_cliente(caso, todas_as_respostas(protocolo, **opcoes))
    markets = universo.baixar_markets(cliente, protocolo)
    coins_list = universo.baixar_coins_list(cliente, protocolo)
    categorias = universo.baixar_categorias(cliente, protocolo)
    defillama = fundamentos.baixar_defillama(cliente)
    estados = fundamentos.estados_por_token(defillama)
    u14 = universo.filtrar_u1_u4(markets, coins_list, categorias, estados, protocolo)
    u56 = universo.filtrar_u5_u6(cliente, u14["membros"], protocolo, ordem_referencia_usd)
    return {
        "protocolo": protocolo,
        "cliente": cliente,
        "markets": markets,
        "coins_list": coins_list,
        "categorias": categorias,
        "defillama": defillama,
        "estados": estados,
        "u14": u14,
        "u56": u56,
    }


def motivo_de(rejeitados: List[Dict[str, Any]], gecko_id: str) -> Optional[str]:
    for item in rejeitados:
        if item["gecko_id"] == gecko_id:
            return item["motivo"]
    return None


def membro_por_gecko(membros: List[Dict[str, Any]], gecko_id: str) -> Optional[Dict[str, Any]]:
    for membro in membros:
        if membro["gecko_id"] == gecko_id:
            return membro
    return None


def proibidos_externos(obj: Any) -> List[str]:
    return [caminho for caminho in quarentena.campos_proibidos_presentes(obj) if not re.fullmatch(r"fontes\[\d+\]\.url", caminho)]


def chamadas_dex(cliente: http_util.Cliente) -> int:
    return cliente.estatisticas().get("api.dexscreener.com", {}).get("chamadas", 0)


class TesteMarkets(CasoComDados):
    def test_para_no_mcap_minimo_deduplica_e_registra_btc(self):
        protocolo = protocolo_teste()
        cliente = novo_cliente(self, respostas_markets(protocolo))
        markets = universo.baixar_markets(cliente, protocolo)
        self.assertEqual(markets["paginas_lidas"], 3)
        self.assertEqual(markets["motivo_parada"], "mcap_abaixo_do_minimo")
        self.assertEqual(markets["duplicadas"], ["zeta-conflito"])
        ids = [moeda["gecko_id"] for moeda in markets["moedas"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 22)
        self.assertEqual(markets["simbolos_top"][quarentena.chave_de_comparacao("btc")], "bitcoin")
        self.assertNotIn(quarentena.chave_de_comparacao("eps"), markets["simbolos_top"])
        self.assertTrue(all(quarentena.eh_chave_de_comparacao(chave) for chave in markets["simbolos_top"]))
        self.assertEqual(markets["moedas"][0]["simbolo_chave"], quarentena.chave_de_comparacao(markets["moedas"][0]["simbolo"]))
        self.assertEqual(markets["btc_usd"]["valor"], 90000.0)
        self.assertEqual(markets["btc_usd"]["source_url"], universo.url_markets(1, 10))
        self.assertIsNone(markets["amostra_mcap_zero"])
        self.assertEqual(len(markets["fontes"]), 3)
        self.assertTrue(all(len(fonte["sha256"]) == 64 for fonte in markets["fontes"]))

    def test_texto_do_emissor_passa_pela_quarentena(self):
        protocolo = protocolo_teste()
        cliente = novo_cliente(self, respostas_markets(protocolo))
        markets = universo.baixar_markets(cliente, protocolo)
        texto = json.dumps(markets, ensure_ascii=False)
        self.assertNotIn("golpe.example", texto)
        self.assertNotIn("imagens.example", texto)
        self.assertEqual(proibidos_externos(markets), [])
        epsilon = membro_por_gecko(markets["moedas"], "epsilon-livre")
        self.assertLessEqual(len(epsilon["nome"]), quarentena.LIMITE_TEXTO_EMISSOR)

    def test_amostra_do_estrato_mcap_zero(self):
        protocolo = protocolo_teste()
        cliente = novo_cliente(self, respostas_markets(protocolo))
        markets = universo.baixar_markets(cliente, protocolo, paginas_amostra_mcap_zero=1)
        self.assertEqual(markets["amostra_mcap_zero"], {"paginas": [4], "n_mcap_zero_ou_nulo": 2, "n_total": 3})
        self.assertNotIn("cauda-a", [moeda["gecko_id"] for moeda in markets["moedas"]])


class TesteCachesSemanais(CasoComDados):
    def test_coins_list_usa_cache_por_sete_dias(self):
        protocolo = protocolo_teste()
        cliente = novo_cliente(self, respostas_coins_list())
        primeira = universo.baixar_coins_list(cliente, protocolo)
        self.assertFalse(primeira["de_cache_semanal"])
        self.assertEqual(
            primeira["plataformas"]["alfa-protocolo"],
            {"arbitrum-one": endereco("a1"), "ethereum": endereco("a2")},
        )
        self.assertNotIn("so-solana", primeira["plataformas"])
        self.assertNotIn("outra-rede", primeira["plataformas"])
        self.assertTrue(all(universo.gecko_id_valido(gecko_id) for gecko_id in primeira["plataformas"]))
        self.assertTrue((self.dados / "descoberta" / "semanal" / "coins_list.json").exists())
        segunda = universo.baixar_coins_list(cliente, protocolo)
        self.assertTrue(segunda["de_cache_semanal"])
        self.assertEqual(segunda["plataformas"], primeira["plataformas"])
        self.assertEqual(cliente.estatisticas()["api.coingecko.com"]["chamadas"], 1)
        self.definir_agora("2026-12-15T12:00:00Z")
        terceira = universo.baixar_coins_list(cliente, protocolo)
        self.assertFalse(terceira["de_cache_semanal"])
        self.assertEqual(cliente.estatisticas()["api.coingecko.com"]["chamadas"], 2)

    def test_categorias_valida_slugs_sem_chamar_slug_desconhecido(self):
        protocolo = protocolo_teste()
        cliente = novo_cliente(self, respostas_categorias(protocolo))
        categorias = universo.baixar_categorias(cliente, protocolo)
        self.assertEqual(categorias["slugs_desconhecidos"], ["categoria-inexistente"])
        self.assertIn("usd-estavel", categorias["por_categoria"]["stablecoins"])
        self.assertEqual(categorias["por_categoria"]["wrapped-tokens"], [])
        self.assertEqual(cliente.estatisticas()["api.coingecko.com"]["chamadas"], 3)
        de_novo = universo.baixar_categorias(cliente, protocolo)
        self.assertTrue(de_novo["de_cache_semanal"])
        self.assertEqual(cliente.estatisticas()["api.coingecko.com"]["chamadas"], 3)

    def test_cache_de_categorias_invalida_quando_o_protocolo_muda(self):
        protocolo = protocolo_teste()
        cliente = novo_cliente(self, respostas_categorias(protocolo))
        universo.baixar_categorias(cliente, protocolo)
        protocolo["universo"]["categorias_excluidas"] = ["stablecoins"]
        outra = universo.baixar_categorias(cliente, protocolo)
        self.assertFalse(outra["de_cache_semanal"])
        self.assertNotIn("wrapped-tokens", outra["por_categoria"])


class TesteFunil(CasoComDados):
    def test_funil_u1_u4_fecha(self):
        resultado = montar_universo(self)
        u14 = resultado["u14"]
        contagens = u14["contagens"]
        rejeicoes = (
            contagens["U1_invalidas"]
            + contagens["U2_faixa"]
            + contagens["U2_mcap_zero"]
            + contagens["U3_redes"]
            + contagens["U4_exclusoes"]
        )
        self.assertEqual(contagens["lidas"], 22)
        self.assertEqual(contagens["lidas"], contagens["membros"] + rejeicoes)
        self.assertEqual(len(u14["rejeitados"]), rejeicoes)
        self.assertEqual(contagens["membros"], len(u14["membros"]))
        self.assertEqual(contagens["U2_faixa"], 4)
        self.assertEqual(contagens["U3_redes"], 1)
        self.assertEqual(motivo_de(u14["rejeitados"], "fdv-alta"), "U2_fdv_acima_do_maximo")
        self.assertEqual(motivo_de(u14["rejeitados"], "so-solana"), "U3_sem_contrato_d4")

    def test_f7_stablecoin_sai_em_u4_e_nao_chega_ao_gate(self):
        resultado = montar_universo(self)
        u14 = resultado["u14"]
        self.assertEqual(motivo_de(u14["rejeitados"], "usd-estavel"), "U4_categoria:stablecoins")
        self.assertEqual(motivo_de(u14["rejeitados"], "tether-sintetico"), "U4_simbolo_excluido")
        self.assertTrue(motivo_de(u14["rejeitados"], "morto-llama").startswith("U4_defillama_"))
        chaves_ut = [membro["gecko_id"] for membro in resultado["u56"]["membros"]]
        for excluido in ("usd-estavel", "tether-sintetico", "morto-llama"):
            self.assertIsNone(membro_por_gecko(u14["membros"], excluido))
            self.assertNotIn(excluido, chaves_ut)
        dex_urls = [fonte["url"] for fonte in resultado["u56"]["fontes"]]
        self.assertFalse(any(endereco("19") in url or endereco("1a") in url for url in dex_urls))

    def test_u4_aplica_a_regra_de_protocolo_morto_sobre_todos_os_protocolos_ligados(self):
        contrato = endereco("e7")
        markets = {"moedas": [{"gecko_id": "tok", "simbolo": "tok", "nome": "Tok", "market_cap": 5e6, "fdv": 6e6, "preco_usd": 1.0}]}
        coins_list = {"plataformas": {"tok": {"ethereum": contrato}}}
        categorias = {"por_categoria": {}, "slugs_desconhecidos": []}
        casos = (
            ("vivo ligado so pelo gecko_id", [{"address": contrato, "deprecated": True}, {}], None),
            ("mortos por motivos diferentes", [{"deprecated": True}, {"deadFrom": "2024-01-01"}], "U4_defillama_morto_em_todos"),
            ("rugged em qualquer um", [{"address": contrato, "rugged": True}, {}], "U4_defillama_rugged"),
        )
        for nome, protocolos, motivo in casos:
            with self.subTest(nome):
                defillama = {
                    "protocolos": [dict({"id": f"p{indice}", "gecko_id": "tok"}, **protocolo) for indice, protocolo in enumerate(protocolos)],
                    "pais": {},
                    "lite": {},
                }
                resultado = universo.filtrar_u1_u4(markets, coins_list, categorias, fundamentos.estados_por_token(defillama), protocolo_teste())
                self.assertEqual(motivo_de(resultado["rejeitados"], "tok"), motivo)
                self.assertEqual(membro_por_gecko(resultado["membros"], "tok") is not None, motivo is None)

    def test_u2_mcap_zero_ou_nulo_fica_fora_e_e_contado(self):
        resultado = montar_universo(self)
        u14 = resultado["u14"]
        self.assertEqual(u14["contagens"]["U2_mcap_zero"], 2)
        self.assertEqual(motivo_de(u14["rejeitados"], "zero-cap"), "U2_mcap_zero")
        self.assertEqual(motivo_de(u14["rejeitados"], "nulo-cap"), "U2_mcap_zero")

    def test_u2_fdv_ausente_fica_com_rotulo(self):
        resultado = montar_universo(self)
        theta = membro_por_gecko(resultado["u56"]["membros"], "theta-novo")
        self.assertIn("fdv_sem_dado", theta["rotulos"])
        self.assertTrue(comum.eh_sem_dado(theta["fdv"]))
        self.assertIsNone(theta["fdv"]["valor"])

    def test_u5_sem_dado_e_idade_curta_ficam_fora(self):
        resultado = montar_universo(self)
        u56 = resultado["u56"]
        self.assertEqual(motivo_de(u56["rejeitados"], "sem-par"), "U5_sem_dado")
        self.assertEqual(motivo_de(u56["rejeitados"], "jovem"), "U5_idade")
        self.assertEqual(motivo_de(u56["rejeitados"], "pouca-liq"), "U6_liquidez")
        contagens = u56["contagens"]
        rejeicoes = sum(contagens[chave] for chave in ("U5_idade", "U5_sem_dado", "U5_fonte_indisponivel", "U6_liquidez", "U6_ordem_d5"))
        self.assertEqual(contagens["entradas"], contagens["membros"] + rejeicoes)
        self.assertEqual(contagens["entradas"], len(resultado["u14"]["membros"]))
        self.assertEqual(len(u56["rejeitados"]), rejeicoes)
        self.assertEqual(contagens["membros"], 9)

    def test_fronteira_chama_token_pairs(self):
        resultado = montar_universo(self)
        u56 = resultado["u56"]
        self.assertEqual(u56["contagens"]["fronteira_token_pairs"], 1)
        self.assertEqual(chamadas_dex(resultado["cliente"]), 6)
        fronteira = membro_por_gecko(u56["membros"], "fronteira")
        self.assertIn("fronteira_token_pairs", fronteira["rotulos"])
        self.assertEqual(fronteira["fontes"]["dexscreener"]["source_urls"][0], URL_FRONTEIRA)
        self.assertAlmostEqual(fronteira["liquidez_soma_usd"]["valor"], 150000.0, delta=1.0)
        self.assertEqual(len(fronteira["pares"]), 2)
        alfa = membro_por_gecko(u56["membros"], "alfa-protocolo")
        self.assertNotIn("fronteira_token_pairs", alfa["rotulos"])

    def test_fronteira_sem_resposta_de_token_pairs_fica_fora(self):
        resultado = montar_universo(self, sem=[URL_FRONTEIRA])
        u56 = resultado["u56"]
        self.assertEqual(motivo_de(u56["rejeitados"], "fronteira"), "U5_fonte_indisponivel")
        self.assertTrue(u56["cobertura_parcial"])
        self.assertEqual([erro["url"] for erro in u56["erros"]], [URL_FRONTEIRA])

    def test_lote_com_erro_declara_cobertura_parcial_sem_inventar_dado(self):
        substituto = {URL_BSC: resposta_fixture(URL_BSC, {"erro": "interno"}, status=500)}
        resultado = montar_universo(self, substituir=substituto)
        u56 = resultado["u56"]
        self.assertEqual(motivo_de(u56["rejeitados"], "gama-dex"), "U5_fonte_indisponivel")
        self.assertTrue(u56["cobertura_parcial"])
        self.assertEqual(u56["erros"][0]["status"], 500)
        self.assertIsNone(membro_por_gecko(u56["membros"], "gama-dex"))

    def test_membros_tem_numeros_com_fonte_e_data(self):
        resultado = montar_universo(self)
        membros = resultado["u56"]["membros"]
        self.assertEqual([membro["asset_key"] for membro in membros], sorted(membro["asset_key"] for membro in membros))
        for membro in membros:
            for campo in ("preco_usd", "market_cap", "liquidez_soma_usd", "liquidez_maior_par_usd", "idade_dias", "volume_24h_usd", "vendas_24h"):
                registro = membro[campo]
                self.assertIsInstance(registro, dict, campo)
                self.assertIsNotNone(registro["valor"], (membro["gecko_id"], campo))
                self.assertTrue(registro["source_url"].startswith("https://"), campo)
                self.assertTrue(registro["observed_at"], campo)
            self.assertTrue(membro["fdv"]["source_url"])
            self.assertEqual(membro["asset_key"], comum.asset_key(membro["rede"], membro["endereco"]))
            self.assertIn("d5_nao_aplicado", membro["rotulos"])
            self.assertGreaterEqual(membro["idade_dias"]["valor"], 30)
        alfa = membro_por_gecko(membros, "alfa-protocolo")
        self.assertEqual(alfa["asset_key"], "arbitrum:" + endereco("a1"))
        self.assertEqual(alfa["contratos"], {"arbitrum": endereco("a1"), "ethereum": endereco("a2")})
        self.assertEqual(len(alfa["pares"]), 3)
        self.assertAlmostEqual(alfa["liquidez_soma_usd"]["valor"], 1400000.0, delta=1.0)
        self.assertAlmostEqual(alfa["liquidez_maior_par_usd"]["valor"], 900000.0, delta=1.0)
        self.assertAlmostEqual(alfa["liquidez_por_rede"]["arbitrum"]["valor"], 1200000.0, delta=1.0)
        self.assertAlmostEqual(alfa["liquidez_por_rede"]["ethereum"]["valor"], 200000.0, delta=1.0)
        self.assertTrue(alfa["liquidez_por_rede"]["ethereum"]["source_url"].startswith("https://api.dexscreener.com/"))

    def test_d5_limita_ordem_a_fracao_do_maior_par(self):
        resultado = montar_universo(self, ordem_referencia_usd=5000.0)
        u56 = resultado["u56"]
        self.assertTrue(u56["d5_aplicado"])
        self.assertEqual(motivo_de(u56["rejeitados"], "fronteira"), "U6_ordem_d5")
        alfa = membro_por_gecko(u56["membros"], "alfa-protocolo")
        self.assertNotIn("d5_nao_aplicado", alfa["rotulos"])
        self.assertTrue(alfa["d5_aplicado"])

    def test_saidas_sem_campos_proibidos_nem_links(self):
        resultado = montar_universo(self)
        texto = json.dumps(resultado["u56"], ensure_ascii=False)
        self.assertEqual(proibidos_externos(resultado["u56"]), [])
        self.assertEqual(quarentena.campos_proibidos_presentes(resultado["u56"]["membros"]), [])
        self.assertNotIn("golpe.example", texto)
        self.assertNotIn("dexscreener.example", texto)
        self.assertNotIn("imagens.example", texto)
        self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])

    def test_endereco_compartilhado_entre_ids_sai_em_u3(self):
        protocolo = protocolo_teste()
        compartilhado = endereco("ab")
        markets = {
            "moedas": [
                {"gecko_id": "moeda-um", "simbolo": "um", "nome": "Um", "market_cap": 5e6, "fdv": 6e6, "preco_usd": 1.0},
                {"gecko_id": "moeda-dois", "simbolo": "dois", "nome": "Dois", "market_cap": 4e6, "fdv": 5e6, "preco_usd": 1.0},
            ]
        }
        coins_list = {
            "plataformas": {
                "moeda-um": {"ethereum": compartilhado, "base": endereco("ac")},
                "moeda-dois": {"ethereum": compartilhado},
            }
        }
        vazio = {"por_categoria": {}, "slugs_desconhecidos": []}
        resultado = universo.filtrar_u1_u4(markets, coins_list, vazio, {"por_gecko_id": {}, "por_asset_key": {}}, protocolo)
        self.assertEqual(motivo_de(resultado["rejeitados"], "moeda-dois"), "U3_endereco_compartilhado")
        um = membro_por_gecko(resultado["membros"], "moeda-um")
        self.assertEqual(um["contratos"], {"base": endereco("ac")})
        self.assertEqual(um["contratos_compartilhados_removidos"], ["ethereum:" + compartilhado])

    def test_sem_estados_do_defillama_falha_fechado(self):
        protocolo = protocolo_teste()
        with self.assertRaises(ValueError):
            universo.filtrar_u1_u4({"moedas": []}, {"plataformas": {}}, {"por_categoria": {}}, None, protocolo)


class TesteArquivoUt(CasoComDados):
    def test_u_t_e_deterministico_e_isolado_em_data(self):
        resultado = montar_universo(self)
        membros = resultado["u56"]["membros"]
        caminho = comum.caminho_dados("descoberta", "u_t", "run-teste.jsonl.gz")
        sha_um = universo.gravar_u_t(caminho, list(reversed(membros)))
        bytes_um = caminho.read_bytes()
        sha_dois = universo.gravar_u_t(caminho, membros)
        self.assertEqual(sha_um, sha_dois)
        self.assertEqual(bytes_um, caminho.read_bytes())
        self.assertEqual(sha_um, universo.sha256_u_t(membros))
        self.assertEqual(universo.ler_u_t(caminho), sorted(membros, key=lambda item: item["asset_key"]))
        with self.assertRaises(comum.ErroIsolamento):
            universo.gravar_u_t(self.dados.parent / "fora.jsonl.gz", membros)

    def test_cli_help_resumo_e_cache_sem_vocabulario_proibido(self):
        resultado = montar_universo(self)
        caminho = comum.caminho_dados("descoberta", "u_t", "run-cli.jsonl.gz")
        universo.gravar_u_t(caminho, resultado["u56"]["membros"])
        saida = io.StringIO()
        with redirect_stdout(saida):
            with self.assertRaises(SystemExit) as fim:
                universo.main(["--help"])
        self.assertEqual(fim.exception.code, 0)
        with redirect_stdout(saida):
            self.assertEqual(universo.main(["resumo", str(caminho)]), 0)
            self.assertEqual(universo.main(["cache"]), 0)
        texto = saida.getvalue()
        self.assertIn("membros: 9", texto)
        self.assertIn("Não é o mercado cripto inteiro", texto)
        self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])
        erros = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(erros):
            self.assertEqual(universo.main(["resumo", str(self.dados / "inexistente.jsonl.gz")]), 2)
            self.assertEqual(universo.main([]), 2)


if __name__ == "__main__":
    unittest.main()
