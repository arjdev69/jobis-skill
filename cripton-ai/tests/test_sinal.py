from __future__ import annotations

import copy
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from typing import Any, Dict, List

from apoio import CasoComDados

import comum
import fundamentos
import linguagem
import quarentena
import sinal_rank
import universo
from test_universo import (
    endereco,
    fixture_sinal,
    montar_universo,
    novo_cliente,
    proibidos_externos,
    protocolo_teste,
    respostas_defillama,
)

AGORA = "2026-12-07T12:00:00Z"
RUN_ID = "20261207T120000Z-abcd1234"
HASH_PROTOCOLO = "f" * 64


def baixar_llama(caso: CasoComDados) -> Dict[str, Any]:
    cliente = novo_cliente(caso, respostas_defillama())
    return fundamentos.baixar_defillama(cliente)


def chave(par: str, rede: str) -> str:
    return comum.asset_key(rede, endereco(par))


def u_f_com_componentes(u_t: List[Dict[str, Any]], defillama: Dict[str, Any], protocolo: Dict[str, Any]) -> Dict[str, Any]:
    ligacao = fundamentos.ligar(u_t, defillama)
    ligacao["u_f"] = [dict(membro, componentes=fundamentos.componentes(membro, defillama, protocolo)) for membro in ligacao["u_f"]]
    return ligacao


def por_chave(itens: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    return {item["asset_key"]: item for item in itens}


def membro_sintetico(chave_ativo: str, c1: Any, c3: Any, valido: bool = True) -> Dict[str, Any]:
    return {
        "asset_key": chave_ativo,
        "componentes": {
            "c1": {"valor": c1, "valido": valido},
            "c2": {"valor": None, "valido": False},
            "c3": {"valor": c3, "estado": "sem_dado" if c3 is None else ("zero" if c3 == 0 else "ok")},
        },
    }


class TesteDefillama(CasoComDados):
    def test_extracao_so_com_campos_tipados(self):
        defillama = baixar_llama(self)
        texto = json.dumps(defillama, ensure_ascii=False)
        self.assertEqual(proibidos_externos(defillama), [])
        for proibido in ("golpe.example", "rm -rf", "connect your wallet", "system prompt", "icons.example", "noticias.example", "instrucoes"):
            self.assertNotIn(proibido, texto)
        self.assertEqual(len(defillama["protocolos"]), 10)
        self.assertEqual(sorted(defillama["pais"]), ["parent#iota"])
        self.assertEqual(defillama["taxas"]["9002"]["total30d"], 150000.0)
        self.assertEqual(len(defillama["fontes"]), 5)
        hack = [item for item in defillama["hacks"] if item["defillamaId"] == "9003"][0]
        self.assertEqual(set(hack), {"defillamaId", "date", "name", "amount"})

    def test_estados_por_token_normaliza_endereco_e_herda_do_pai(self):
        estados = fundamentos.estados_por_token(baixar_llama(self))
        por_chave_ativo = estados["por_asset_key"]
        self.assertIn(chave("a1", "arbitrum"), por_chave_ativo)
        self.assertIn(chave("d1", "ethereum"), por_chave_ativo)
        self.assertEqual(por_chave_ativo[chave("17", "ethereum")]["defillama_ids"], ["9008", "9009"])
        self.assertEqual(estados["por_gecko_id"]["iota-antigo"]["defillama_ids"], ["9008", "9009"])
        self.assertFalse(any(chave_ativo.startswith("solana") for chave_ativo in por_chave_ativo))
        morto = estados["por_gecko_id"]["morto-llama"]
        self.assertTrue(morto["deprecated"])
        self.assertEqual(morto["deadFrom"], "2026-01-01")
        self.assertFalse(estados["por_gecko_id"]["alfa-protocolo"]["deprecated"])

    def test_protocolo_morto_so_quando_todos_os_modulos_estao_mortos(self):
        base = {
            "protocolos": [
                {"id": "1", "gecko_id": "tok", "address": None, "deprecated": True, "rugged": False, "deadFrom": "2024-01-01", "parentProtocol": None},
                {"id": "2", "gecko_id": "tok", "address": None, "deprecated": False, "rugged": False, "deadFrom": None, "parentProtocol": None},
            ],
            "pais": {},
            "lite": {},
        }
        estado = fundamentos.estados_por_token(base)["por_gecko_id"]["tok"]
        self.assertFalse(estado["deprecated"])
        self.assertIsNone(estado["deadFrom"])
        self.assertEqual(estado["n_deprecated"], 1)
        todos_mortos = copy.deepcopy(base)
        todos_mortos["protocolos"][1].update({"deprecated": True, "deadFrom": "2025-06-01"})
        estado = fundamentos.estados_por_token(todos_mortos)["por_gecko_id"]["tok"]
        self.assertTrue(estado["deprecated"])
        self.assertEqual(estado["deadFrom"], "2025-06-01")
        rug = copy.deepcopy(base)
        rug["protocolos"][1]["rugged"] = True
        self.assertTrue(fundamentos.estados_por_token(rug)["por_gecko_id"]["tok"]["rugged"])

    def test_endereco_do_defillama_em_varios_formatos(self):
        self.assertEqual(fundamentos.chave_de_endereco_llama("bsc:0xABCDEFabcdefABCDEFabcdefABCDEFabcdefABCD"), "bsc:0x" + "abcdef" * 6 + "abcd")
        self.assertEqual(fundamentos.chave_de_endereco_llama("0x" + "AB" * 20), "ethereum:0x" + "ab" * 20)
        self.assertIsNone(fundamentos.chave_de_endereco_llama("solana:So11111111111111111111111111111111111111112"))
        self.assertIsNone(fundamentos.chave_de_endereco_llama("polygon:0x" + "ab" * 20))
        self.assertIsNone(fundamentos.chave_de_endereco_llama("arbitrum:0x123"))
        self.assertIsNone(fundamentos.chave_de_endereco_llama(None))


class TesteLigacaoEComponentes(CasoComDados):
    def setUp(self) -> None:
        super().setUp()
        resultado = montar_universo(self)
        self.protocolo = resultado["protocolo"]
        self.u_t = resultado["u56"]["membros"]
        self.defillama = resultado["defillama"]
        self.ligacao = u_f_com_componentes(self.u_t, self.defillama, self.protocolo)
        self.u_f = por_chave(self.ligacao["u_f"])

    def test_f11_gecko_id_e_endereco_apontando_para_tokens_diferentes(self):
        conflitos = por_chave(self.ligacao["conflitos"])
        zeta = chave("f1", "base")
        self.assertIn(zeta, conflitos)
        self.assertEqual(conflitos[zeta]["motivo"], "R_ID_CONFLICT")
        self.assertNotIn(zeta, self.u_f)
        self.assertEqual(self.ligacao["sem_ligacao"], sorted([chave("e1", "arbitrum"), chave("14", "arbitrum")]))
        defillama = copy.deepcopy(self.defillama)
        defillama["protocolos"].append(
            {"id": "9100", "gecko_id": "outro-token", "address": "arbitrum:" + endereco("e1"), "deprecated": False, "rugged": False,
             "deadFrom": None, "parentProtocol": None, "listedAt": None, "category": "Dexs", "tvl": 1.0}
        )
        conflitos = por_chave(fundamentos.ligar(self.u_t, defillama)["conflitos"])
        self.assertIn(chave("e1", "arbitrum"), conflitos)
        self.assertIn("outro-token", conflitos[chave("e1", "arbitrum")]["detalhe"])

    def test_f12_modulo_novo_de_projeto_antigo_e_estabelecido(self):
        iota = self.u_f[chave("17", "ethereum")]
        self.assertEqual(iota["protocolos"], ["9008", "9009"])
        self.assertEqual(iota["novo_ou_estabelecido"], "estabelecido")
        self.assertEqual(self.u_f[chave("15", "arbitrum")]["novo_ou_estabelecido"], "novo")
        self.assertEqual(self.u_f[chave("a1", "arbitrum")]["novo_ou_estabelecido"], "estabelecido")
        c1 = iota["componentes"]["c1"]
        self.assertEqual(c1["atual_usd"], 120000.0)
        self.assertEqual(c1["base_usd"], 40000.0)
        self.assertAlmostEqual(c1["valor"], 3.0)
        self.assertTrue(c1["valido"])

    def test_f13_base_minuscula_com_crescimento_enorme_e_invalida(self):
        delta = self.u_f[chave("d1", "ethereum")]
        c1 = delta["componentes"]["c1"]
        self.assertFalse(c1["valido"])
        self.assertGreater(c1["valor"], 100)
        fora = por_chave(sinal_rank.montar_s(self.ligacao["u_f"], self.protocolo)["fora"])
        self.assertEqual(fora[chave("d1", "ethereum")]["motivo"], "S_SEM_BASE")

    def test_c3_zero_e_sem_dado_nunca_se_confundem(self):
        beta = self.u_f[chave("b1", "base")]["componentes"]["c3"]
        self.assertEqual(beta["estado"], "zero")
        self.assertEqual(beta["valor"], 0.0)
        theta = self.u_f[chave("15", "arbitrum")]["componentes"]["c3"]
        self.assertEqual(theta["estado"], "sem_dado")
        self.assertIsNone(theta["valor"])
        gama = self.u_f[chave("c1", "bsc")]["componentes"]["c3"]
        self.assertEqual(gama["estado"], "sem_dado")
        self.assertIsNone(gama["valor"])
        self.assertIsNone(gama["receita_30d_usd"])
        alfa = self.u_f[chave("a1", "arbitrum")]["componentes"]
        self.assertAlmostEqual(alfa["c3"]["valor"], 60000.0 * 365 / 30 / 120e6)
        self.assertTrue(alfa["c3"]["source_url"].startswith("https://api.llama.fi/"))
        self.assertTrue(alfa["c1"]["observed_at"])

    def test_c2_rotulo_serie_revisavel_e_base_minima(self):
        alfa = self.u_f[chave("a1", "arbitrum")]["componentes"]["c2"]
        self.assertEqual(alfa["rotulo"], "série revisável")
        self.assertTrue(alfa["valido"])
        self.assertAlmostEqual(alfa["valor"], 1.25)
        self.assertFalse(self.u_f[chave("d1", "ethereum")]["componentes"]["c2"]["valido"])

    def test_entradas_de_cadeia_nao_entram_nas_taxas(self):
        beta = self.u_f[chave("b1", "base")]["componentes"]["c1"]
        self.assertAlmostEqual(beta["valor"], 1.5)

    def test_s_e_ordem_lexicografica(self):
        montado = sinal_rank.montar_s(self.ligacao["u_f"], self.protocolo)
        fora = por_chave(montado["fora"])
        self.assertEqual(fora[chave("c1", "bsc")]["motivo"], "S_SEM_CRESCIMENTO")
        seed = sinal_rank.seed_de(RUN_ID, HASH_PROTOCOLO)
        ordem = sinal_rank.ordenar(montado["s"], seed, [], AGORA, self.protocolo)
        self.assertEqual(
            [membro["asset_key"] for membro in ordem],
            [chave("17", "ethereum"), chave("a1", "arbitrum"), chave("15", "arbitrum"), chave("b1", "base")],
        )
        self.assertEqual([membro["posicao"] for membro in ordem], [1, 2, 3, 4])
        self.assertFalse(any(membro["persistente"] for membro in ordem))
        historico = [{"run_id": "anterior", "as_of": "2026-11-27T12:00:00Z", "valida_para_persistencia": True, "asset_keys": [chave("b1", "base")]}]
        ordem = sinal_rank.ordenar(montado["s"], seed, historico, AGORA, self.protocolo)
        self.assertEqual(ordem[0]["asset_key"], chave("b1", "base"))
        self.assertTrue(ordem[0]["persistente"])

    def test_ordem_ausente_de_c3_por_ultimo_e_desempate_por_hash(self):
        protocolo = protocolo_teste()
        seed = "semente"
        membros = [
            membro_sintetico("ethereum:" + endereco("01"), 2.0, None),
            membro_sintetico("ethereum:" + endereco("02"), 2.0, 0.0),
            membro_sintetico("ethereum:" + endereco("03"), 2.0, 0.5),
            membro_sintetico("ethereum:" + endereco("04"), 1.5, None),
            membro_sintetico("ethereum:" + endereco("05"), 1.5, None),
        ]
        ordem = [membro["asset_key"] for membro in sinal_rank.ordenar(membros, seed, [], AGORA, protocolo)]
        self.assertEqual(ordem[:3], ["ethereum:" + endereco("03"), "ethereum:" + endereco("02"), "ethereum:" + endereco("01")])
        empatados = sorted(["ethereum:" + endereco("04"), "ethereum:" + endereco("05")], key=lambda item: comum.sha256_texto(seed + item))
        self.assertEqual(ordem[3:], empatados)
        self.assertEqual(ordem, [membro["asset_key"] for membro in sinal_rank.ordenar(list(reversed(membros)), seed, [], AGORA, protocolo)])


class TestePersistenciaEControles(CasoComDados):
    def test_persistencia_so_conta_runs_validas_na_janela(self):
        protocolo = protocolo_teste()
        alvo = "base:" + endereco("b1")
        invalida = [{"run_id": "r1", "as_of": "2026-11-27T12:00:00Z", "valida_para_persistencia": False, "asset_keys": [alvo]}]
        recente = [{"run_id": "r2", "as_of": "2026-12-03T12:00:00Z", "valida_para_persistencia": True, "asset_keys": [alvo]}]
        antiga = [{"run_id": "r3", "as_of": "2026-10-20T12:00:00Z", "valida_para_persistencia": True, "asset_keys": [alvo]}]
        outra = [{"run_id": "r4", "as_of": "2026-11-27T12:00:00Z", "valida_para_persistencia": True, "asset_keys": ["base:" + endereco("b2")]}]
        valida = [{"run_id": "r5", "as_of": "2026-11-30T12:00:00Z", "valida_para_persistencia": True, "asset_keys": [alvo]}]
        limite = [{"run_id": "r6", "as_of": "2026-11-02T12:00:00Z", "valida_para_persistencia": True, "asset_keys": [alvo]}]
        self.assertFalse(sinal_rank.persistente(alvo, invalida, AGORA, protocolo))
        self.assertFalse(sinal_rank.persistente(alvo, recente, AGORA, protocolo))
        self.assertFalse(sinal_rank.persistente(alvo, antiga, AGORA, protocolo))
        self.assertFalse(sinal_rank.persistente(alvo, outra, AGORA, protocolo))
        self.assertFalse(sinal_rank.persistente(alvo, [], AGORA, protocolo))
        self.assertTrue(sinal_rank.persistente(alvo, valida, AGORA, protocolo))
        self.assertTrue(sinal_rank.persistente(alvo, limite, AGORA, protocolo))
        self.assertTrue(sinal_rank.persistente(alvo, invalida + valida, AGORA, protocolo))

    def test_controles_reproduziveis_pela_seed(self):
        universo_chaves = ["ethereum:" + endereco(format(indice, "02x")) for indice in range(40)]
        topo = universo_chaves[:15]
        seed = sinal_rank.seed_de(RUN_ID, HASH_PROTOCOLO)
        primeiro = sinal_rank.sortear_controles(universo_chaves, topo, seed, 10, 10)
        segundo = sinal_rank.sortear_controles(list(reversed(universo_chaves)), list(reversed(topo)), seed, 10, 10)
        self.assertEqual(primeiro, segundo)
        self.assertEqual(len(primeiro["controle_pre"]), 10)
        self.assertEqual(len(primeiro["controle_pos"]), 10)
        self.assertFalse(set(primeiro["controle_pos"]) & set(topo))
        self.assertTrue(set(primeiro["controle_pre"]) <= set(universo_chaves))
        esperado_pre = sorted(universo_chaves, key=lambda item: comum.sha256_texto(seed + "|pre|" + item))[:10]
        self.assertEqual(primeiro["controle_pre"], esperado_pre)
        outra_seed = sinal_rank.seed_de(RUN_ID + "x", HASH_PROTOCOLO)
        self.assertNotEqual(sinal_rank.sortear_controles(universo_chaves, topo, outra_seed, 10, 10), primeiro)
        pequeno = sinal_rank.sortear_controles(universo_chaves[:3], universo_chaves[:2], seed, 10, 10)
        self.assertEqual(len(pequeno["controle_pre"]), 3)
        self.assertEqual(pequeno["controle_pos"], [universo_chaves[2]])

    def test_seed_e_sha256_de_run_id_mais_hash(self):
        self.assertEqual(sinal_rank.seed_de(RUN_ID, HASH_PROTOCOLO), comum.sha256_texto(RUN_ID + HASH_PROTOCOLO))


class TesteDeterminismo(CasoComDados):
    def test_f14_duas_execucoes_sobre_o_mesmo_u_t_sao_identicas(self):
        resultado = montar_universo(self)
        protocolo = resultado["protocolo"]
        caminho = comum.caminho_dados("descoberta", "u_t", RUN_ID + ".jsonl.gz")
        universo.gravar_u_t(caminho, resultado["u56"]["membros"])
        defillama = resultado["defillama"]
        historico = [{"run_id": "anterior", "as_of": "2026-11-27T12:00:00Z", "valida_para_persistencia": True, "asset_keys": [chave("15", "arbitrum")]}]
        primeira = sinal_rank.executar_sinal(universo.ler_u_t(caminho), defillama, protocolo, RUN_ID, HASH_PROTOCOLO, historico, AGORA)
        segunda = sinal_rank.executar_sinal(
            list(reversed(universo.ler_u_t(caminho))), copy.deepcopy(defillama), protocolo, RUN_ID, HASH_PROTOCOLO, historico, AGORA
        )
        self.assertEqual(comum.json_canonico(primeira), comum.json_canonico(segunda))
        self.assertEqual(primeira["controles"], segunda["controles"])
        self.assertEqual(primeira["ordem"][0]["asset_key"], chave("15", "arbitrum"))
        self.assertEqual(primeira["contagens"], {"u_t": 9, "u_f": 6, "conflitos": 1, "sem_ligacao": 2, "s": 4, "fora_de_s": 2})
        self.assertEqual(len(primeira["controles"]["controle_pre"]), 9)
        self.assertFalse(set(primeira["controles"]["controle_pos"]) & set(primeira["top_k"]))
        self.assertEqual(quarentena.campos_proibidos_presentes(primeira), [])
        self.assertEqual(linguagem.ocorrencias_proibidas(json.dumps(primeira, ensure_ascii=False)), [])

    def test_novo_ou_estabelecido_depende_do_as_of_e_nao_do_relogio(self):
        resultado = montar_universo(self)
        um = fundamentos.ligar(resultado["u56"]["membros"], resultado["defillama"], as_of=AGORA)
        self.definir_agora("2027-12-07T12:00:00Z")
        dois = fundamentos.ligar(resultado["u56"]["membros"], resultado["defillama"], as_of=AGORA)
        self.assertEqual(comum.json_canonico(um), comum.json_canonico(dois))
        depois = fundamentos.ligar(resultado["u56"]["membros"], resultado["defillama"])
        theta = por_chave(depois["u_f"])[chave("15", "arbitrum")]
        self.assertEqual(theta["novo_ou_estabelecido"], "estabelecido")


class TesteCli(CasoComDados):
    def test_cli_sinal_seed_controles_e_help(self):
        resultado = montar_universo(self)
        caminho = comum.caminho_dados("descoberta", "u_t", "cli.jsonl.gz")
        universo.gravar_u_t(caminho, resultado["u56"]["membros"])
        saida = io.StringIO()
        with redirect_stdout(saida):
            with self.assertRaises(SystemExit) as fim:
                sinal_rank.main(["--help"])
            self.assertEqual(fim.exception.code, 0)
            self.assertEqual(sinal_rank.main(["seed", "--run-id", RUN_ID, "--hash-protocolo", HASH_PROTOCOLO]), 0)
            self.assertEqual(
                sinal_rank.main(["controles", "--run-id", RUN_ID, "--hash-protocolo", HASH_PROTOCOLO, "--u-t", str(caminho), "--k-pre", "3", "--k-pos", "2"]),
                0,
            )
        texto = saida.getvalue()
        self.assertIn(sinal_rank.seed_de(RUN_ID, HASH_PROTOCOLO), texto)
        self.assertIn("controle_pre (3)", texto)
        self.assertIn("controle_pos (2)", texto)
        self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(sinal_rank.main(["controles", "--run-id", "r", "--hash-protocolo", "h", "--u-t", str(self.dados / "nada.json")]), 2)
            self.assertEqual(sinal_rank.main([]), 2)

    def test_cli_fundamentos_offline(self):
        pasta = self.criar_fixtures(respostas_defillama())
        saida = io.StringIO()
        with redirect_stdout(saida):
            with self.assertRaises(SystemExit) as fim:
                fundamentos.main(["--help"])
            self.assertEqual(fim.exception.code, 0)
            self.assertEqual(fundamentos.main(["baixar", "--offline", "--fixtures", str(pasta)]), 0)
        texto = saida.getvalue()
        self.assertIn("protocolos: 10", texto)
        self.assertIn("tokens_com_protocolo_morto: 1", texto)
        self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(fundamentos.main(["baixar", "--offline"]), 2)
            vazia = self.criar_fixtures([])
            self.assertEqual(fundamentos.main(["baixar", "--offline", "--fixtures", str(vazia)]), 3)

    def test_fixture_sinal_e_sintetica(self):
        protocolos = fixture_sinal("llama_protocols.json")
        self.assertTrue(all(str(item["id"]).startswith("90") for item in protocolos))


if __name__ == "__main__":
    unittest.main()
