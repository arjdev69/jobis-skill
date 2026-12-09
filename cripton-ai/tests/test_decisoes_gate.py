from __future__ import annotations

import copy
import re
import unittest
from typing import Any, Dict, List, Optional
from unittest import mock

from test_gate import (
    ENDERECO_ADMIN,
    ENDERECO_DEPLOYER,
    ENDERECO_PAR,
    ENDERECO_PAR_2,
    ENDERECO_TOKEN,
    PROTOCOLO,
    SIMBOLOS_TOP,
    CasoGate,
    Cenario,
    par_dex,
)

import fundamentos
import gate
import linguagem
import mercado

GECKO_ID_CENARIO = "token-sintetico"
LIQ_COTACAO_ARB_HONESTA = 304.3
LIQ_HONESTA_ARB_USD = 2.0 * LIQ_COTACAO_ARB_HONESTA * 3000.0
REPORTADA_RAMSES_USD = 11_947.0


def endereco_par(indice: int) -> str:
    return "0x" + "a" * 38 + f"{indice:02x}"


def lp_so_nft() -> List[Dict[str, Any]]:
    return [
        {"address": ENDERECO_DEPLOYER, "is_contract": 0, "is_locked": 0, "NFT_list": [{"NFT_id": "11", "amount": "1"}]},
        {"address": ENDERECO_ADMIN, "is_contract": 1, "percent": "0.4", "is_locked": 0, "NFT_list": [{"NFT_id": "12", "amount": "1"}]},
    ]


REMOVER = object()


def protocolo_com(**alteracoes: Any) -> Dict[str, Any]:
    protocolo = copy.deepcopy(PROTOCOLO)
    for chave, conteudo in alteracoes.items():
        if conteudo is REMOVER:
            protocolo["gate"].pop(chave, None)
        else:
            protocolo["gate"][chave] = conteudo
    return protocolo


class CasoDecisoes(CasoGate):
    def rodar_com_protocolo(self, cenario: Cenario, protocolo: Dict[str, Any], modo: str = gate.MODO_DESCOBRIR) -> Dict[str, Any]:
        contexto = gate.contexto_de_membro(cenario.membro(), modo, protocolo, simbolos_top=SIMBOLOS_TOP)
        return gate.executar_gate(self.cliente_de(cenario.respostas()), contexto, {"goplus": 25})

    def par_g1(self, resultado: Dict[str, Any], endereco: str) -> Dict[str, Any]:
        return [par for par in resultado["etapas"]["G1"]["brutos"]["pares"] if par["endereco_par"] == endereco][0]

    def assert_sem_vocabulario_proibido(self, resultado: Dict[str, Any]) -> None:
        textos: List[str] = []

        def coletar(obj: Any) -> None:
            if isinstance(obj, dict):
                for chave, conteudo in obj.items():
                    textos.append(str(chave))
                    coletar(conteudo)
            elif isinstance(obj, list):
                for item in obj:
                    coletar(item)
            elif isinstance(obj, str):
                textos.append(obj)

        coletar(resultado)
        self.assertEqual(linguagem.ocorrencias_proibidas("\n".join(textos)), [])


def cenario_arb_ramses() -> Cenario:
    cenario = Cenario()
    cenario.pares_brutos = [
        par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=LIQ_COTACAO_ARB_HONESTA, versao="v3"),
        par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR_2, liq_cotacao=0.2, liq_usd=REPORTADA_RAMSES_USD, versao="v2"),
    ]
    return cenario


class TesteM1LiquidezInfladaMaterial(CasoDecisoes):
    def test_par_v2_inflado_pequeno_tipo_arb_nao_veta_e_fica_fora_da_soma(self):
        resultado = self.rodar(cenario_arb_ramses())
        self.assertNotIn(gate.G_LIQ_INFLADA, resultado["vetos"])
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertIn(gate.ROTULO_PAR_INFLADO_FORA_DA_SOMA, resultado["rotulos"])
        self.assertIn(gate.ROTULO_PAR_INFLADO_FORA_DA_SOMA, resultado["etapas"]["G1"]["rotulos"])
        g1 = resultado["etapas"]["G1"]["brutos"]
        inflado = self.par_g1(resultado, ENDERECO_PAR_2)
        self.assertTrue(inflado["inflada"])
        self.assertIs(inflado["material"], False)
        self.assertIs(inflado["maior_por_reportada"], False)
        self.assertAlmostEqual(inflado["fracao_da_reportada"], REPORTADA_RAMSES_USD / (LIQ_HONESTA_ARB_USD + REPORTADA_RAMSES_USD), places=9)
        self.assertLess(inflado["fracao_da_reportada"], 0.01)
        self.assertIsNone(inflado["conservadora_usd"])
        self.assertEqual(g1["pares_inflados_fora_da_soma"], [ENDERECO_PAR_2])
        self.assertAlmostEqual(g1["liquidez_soma_usd"], LIQ_HONESTA_ARB_USD, places=2)
        self.assertEqual(g1["materialidade"]["fracao_material"], 0.1)
        self.assertAlmostEqual(g1["materialidade"]["soma_reportada_usd"], LIQ_HONESTA_ARB_USD + REPORTADA_RAMSES_USD, places=2)
        honesto = self.par_g1(resultado, ENDERECO_PAR)
        self.assertIs(honesto["material"], True)
        self.assertIs(honesto["maior_por_reportada"], True)

    def test_caso_nof_par_inflado_maior_continua_vetando(self):
        cenario = Cenario()
        cenario.pares_brutos = [
            par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=2.62, liq_usd=51_800_000.0, versao="v2"),
            par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR_2, liq_cotacao=50.0, versao="v3"),
        ]
        resultado = self.rodar(cenario, gate.MODO_INVESTIGAR)
        self.assertIn(gate.G_LIQ_INFLADA, resultado["vetos"])
        self.assertNotIn(gate.ROTULO_PAR_INFLADO_FORA_DA_SOMA, resultado["rotulos"])
        inflado = self.par_g1(resultado, ENDERECO_PAR)
        self.assertIs(inflado["maior_por_reportada"], True)
        self.assertIs(inflado["material"], True)
        self.assertGreater(inflado["fracao_da_reportada"], 0.99)
        self.assertEqual(resultado["etapas"]["G1"]["brutos"]["pares_inflados_fora_da_soma"], [])
        self.assertAlmostEqual(resultado["etapas"]["G1"]["brutos"]["liquidez_soma_usd"], 300_000.0, places=2)

    def test_par_inflado_com_fracao_no_limiar_e_material_e_veta(self):
        cenario = Cenario()
        cenario.pares_brutos = [
            par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=150.0, versao="v3"),
            par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR_2, liq_cotacao=1.0, liq_usd=100_000.0, versao="v2"),
        ]
        resultado = self.rodar(cenario, gate.MODO_INVESTIGAR)
        inflado = self.par_g1(resultado, ENDERECO_PAR_2)
        self.assertEqual(inflado["fracao_da_reportada"], 0.1)
        self.assertIs(inflado["maior_por_reportada"], False)
        self.assertIs(inflado["material"], True)
        self.assertIn(gate.G_LIQ_INFLADA, resultado["vetos"])

    def test_par_inflado_logo_abaixo_do_limiar_nao_veta(self):
        cenario = Cenario()
        cenario.pares_brutos = [
            par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=150.0, versao="v3"),
            par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR_2, liq_cotacao=1.0, liq_usd=99_000.0, versao="v2"),
        ]
        resultado = self.rodar(cenario)
        inflado = self.par_g1(resultado, ENDERECO_PAR_2)
        self.assertLess(inflado["fracao_da_reportada"], 0.1)
        self.assertIs(inflado["material"], False)
        self.assertNotIn(gate.G_LIQ_INFLADA, resultado["vetos"])
        self.assertIn(gate.ROTULO_PAR_INFLADO_FORA_DA_SOMA, resultado["rotulos"])
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])

    def test_empate_no_maior_par_conta_como_maior(self):
        cenario = Cenario()
        cenario.pares_brutos = [par_dex("ethereum", ENDERECO_TOKEN, endereco_par(indice), liq_cotacao=50.0, versao="v3") for indice in range(11)]
        cenario.pares_brutos.append(par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR_2, liq_cotacao=1.0, liq_usd=300_000.0, versao="v2"))
        resultado = self.rodar(cenario, gate.MODO_INVESTIGAR)
        inflado = self.par_g1(resultado, ENDERECO_PAR_2)
        self.assertLess(inflado["fracao_da_reportada"], 0.1)
        self.assertIs(inflado["maior_por_reportada"], True)
        self.assertIs(inflado["material"], True)
        self.assertIn(gate.G_LIQ_INFLADA, resultado["vetos"])

    def test_fracao_material_vem_do_protocolo(self):
        resultado = self.rodar_com_protocolo(cenario_arb_ramses(), protocolo_com(liq_inflada_fracao_material=0.005))
        self.assertIn(gate.G_LIQ_INFLADA, resultado["vetos"])
        self.assertEqual(resultado["etapas"]["G1"]["brutos"]["materialidade"]["fracao_material"], 0.005)

    def test_saida_sem_vocabulario_proibido(self):
        self.assert_sem_vocabulario_proibido(self.rodar(cenario_arb_ramses(), gate.MODO_INVESTIGAR))

    def test_par_inflado_com_exatos_dez_por_cento_da_reportada_veta(self):
        cenario = Cenario()
        cenario.pares_brutos = [
            par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=90_000.45 / 6000.0, liq_usd=90_000.45, versao="v3"),
            par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR_2, liq_cotacao=0.01, liq_usd=10_000.05, versao="v2"),
        ]
        resultado = self.rodar(cenario)
        self.assertIs(self.par_g1(resultado, ENDERECO_PAR_2)["material"], True)
        self.assertIn(gate.G_LIQ_INFLADA, resultado["vetos"])


class TesteM2ParSemVersao(CasoDecisoes):
    def test_sem_versao_com_razao_alta_e_maior_par_vira_nao_verificado(self):
        cenario = Cenario()
        cenario.pares_brutos = [par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=20.0, liq_usd=500_000.0, versao=None)]
        resultado = self.rodar(cenario)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertEqual(resultado["etapas"]["G1"]["estado"], gate.ESTADO_NAO_VERIFICADO)
        self.assertIn(gate.NV_LIQUIDEZ, resultado["nao_verificado"])
        self.assertEqual(resultado["vetos"], [])
        g1 = resultado["etapas"]["G1"]["brutos"]
        self.assertEqual(g1["motivo_razao_alta_sem_versao"], gate.MOTIVO_RAZAO_ALTA_SEM_VERSAO_MATERIAL)
        self.assertEqual(g1["pares_razao_alta_sem_versao_materiais"], [ENDERECO_PAR])
        self.assertIn(gate.ROTULO_POOL_VERSAO_DESCONHECIDA, resultado["rotulos"])
        self.assertNotIn(gate.ROTULO_RAZAO_ALTA_SEM_VERSAO, resultado["rotulos"])
        par = self.par_g1(resultado, ENDERECO_PAR)
        self.assertIs(par["razao_alta_sem_versao"], True)
        self.assertGreater(par["razao"], 3)
        self.assertAlmostEqual(g1["liquidez_soma_usd"], 120_000.0, places=2)

    def test_sem_versao_com_razao_alta_e_fracao_material_vira_nao_verificado(self):
        cenario = Cenario()
        cenario.pares_brutos = [
            par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=150.0, versao="v3"),
            par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR_2, liq_cotacao=3.0, liq_usd=100_000.0, versao=None),
        ]
        resultado = self.rodar(cenario)
        self.assertIn(gate.NV_LIQUIDEZ, resultado["nao_verificado"])
        self.assertEqual(resultado["etapas"]["G1"]["brutos"]["pares_razao_alta_sem_versao_materiais"], [ENDERECO_PAR_2])

    def test_sem_versao_com_razao_alta_pequeno_fica_na_soma_com_rotulos(self):
        cenario = Cenario()
        cenario.pares_brutos = [
            par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=LIQ_COTACAO_ARB_HONESTA, versao="v3"),
            par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR_2, liq_cotacao=2.0, liq_usd=50_000.0, versao=None),
        ]
        resultado = self.rodar(cenario)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])
        for rotulo in (gate.ROTULO_POOL_VERSAO_DESCONHECIDA, gate.ROTULO_RAZAO_ALTA_SEM_VERSAO):
            self.assertIn(rotulo, resultado["rotulos"])
            self.assertIn(rotulo, resultado["etapas"]["G1"]["rotulos"])
        par = self.par_g1(resultado, ENDERECO_PAR_2)
        self.assertIs(par["material"], False)
        self.assertAlmostEqual(par["conservadora_usd"], 12_000.0, places=2)
        self.assertAlmostEqual(resultado["etapas"]["G1"]["brutos"]["liquidez_soma_usd"], LIQ_HONESTA_ARB_USD + 12_000.0, places=2)
        self.assertNotIn("motivo_razao_alta_sem_versao", resultado["etapas"]["G1"]["brutos"])

    def test_sem_versao_com_razao_normal_so_tem_rotulo_de_versao(self):
        cenario = Cenario()
        cenario.pares_brutos = [par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, versao=None)]
        resultado = self.rodar(cenario)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertIn(gate.ROTULO_POOL_VERSAO_DESCONHECIDA, resultado["rotulos"])
        self.assertNotIn(gate.ROTULO_RAZAO_ALTA_SEM_VERSAO, resultado["rotulos"])
        self.assertIs(self.par_g1(resultado, ENDERECO_PAR)["razao_alta_sem_versao"], False)

    def test_par_v3_desbalanceado_nao_entra_na_regra_sem_versao(self):
        cenario = Cenario()
        cenario.pares_brutos = [par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=20.0, liq_usd=500_000.0, versao="v3")]
        resultado = self.rodar(cenario)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertEqual(resultado["etapas"]["G1"]["brutos"]["pares_razao_alta_sem_versao_materiais"], [])

    def test_resumo_do_universo_nao_muda_para_par_sem_versao(self):
        pares = [
            mercado.extrair_par(par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=20.0, liq_usd=500_000.0, versao=None)),
            mercado.extrair_par(par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR_2, liq_cotacao=2.0, liq_usd=50_000.0, versao=None)),
        ]
        resumo = mercado.resumo_mercado(pares, 3.0)
        self.assertEqual(resumo["n_pares_contabilizados"], 2)
        self.assertEqual(resumo["pares_inflados"], [])
        self.assertAlmostEqual(resumo["liquidez_soma_usd"], 132_000.0, places=2)
        self.assertAlmostEqual(resumo["liquidez_maior_par_usd"], 120_000.0, places=2)


def cenario_sem_cannot_sell_all(rede: str = "ethereum") -> Cenario:
    cenario = Cenario(rede=rede)
    del cenario.goplus["cannot_sell_all"]
    return cenario


class TesteM3CannotSellAllAusente(CasoDecisoes):
    def assert_nv_por_cannot_sell_all(self, resultado: Dict[str, Any]) -> None:
        g3 = resultado["etapas"]["G3"]
        self.assertIn(gate.NV_GOPLUS_CAMPOS_NULOS, resultado["nao_verificado"])
        self.assertIn("cannot_sell_all", g3["brutos"]["campos_nulos"])
        self.assertEqual(g3["brutos"]["campos_ausentes_tolerados"], [])
        self.assertIs(g3["brutos"]["simulacao_honeypot_ok"], False)
        self.assertNotIn(gate.ROTULO_CANNOT_SELL_ALL_SEM_DADO, resultado["rotulos"])
        self.assertNotEqual(resultado["veredito"], gate.VEREDITO_APROVADO)

    def test_ausente_com_simulacao_ok_e_lacuna_tolerada_com_rotulo(self):
        for modo in gate.MODOS:
            with self.subTest(modo=modo):
                resultado = self.rodar(cenario_sem_cannot_sell_all(), modo)
                g3 = resultado["etapas"]["G3"]
                self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])
                self.assertEqual(g3["brutos"]["campos_ausentes_tolerados"], ["cannot_sell_all"])
                self.assertNotIn("cannot_sell_all", g3["brutos"]["campos_nulos"])
                self.assertIs(g3["brutos"]["simulacao_honeypot_ok"], True)
                self.assertIsNone(g3["brutos"]["flags"]["cannot_sell_all"])
                self.assertEqual(g3["brutos"]["regra_cannot_sell_all_ausente"], "nv_sem_simulacao_ok")
                self.assertIn(gate.ROTULO_CANNOT_SELL_ALL_SEM_DADO, g3["rotulos"])
                self.assertIn(gate.ROTULO_CANNOT_SELL_ALL_SEM_DADO, resultado["rotulos"])

    def test_valor_vazio_conta_como_ausente(self):
        cenario = Cenario()
        cenario.goplus["cannot_sell_all"] = ""
        tolerado = self.rodar(cenario)
        self.assertEqual(tolerado["etapas"]["G3"]["brutos"]["campos_ausentes_tolerados"], ["cannot_sell_all"])
        cenario.status_honeypot = 404
        cenario.honeypot = {"code": 404, "error": "Token not found"}
        self.assert_nv_por_cannot_sell_all(self.rodar(cenario))

    def test_ausente_sem_simulacao_bem_sucedida_vira_nao_verificado(self):
        def sem_cobertura(cenario: Cenario) -> None:
            cenario.status_honeypot = 404
            cenario.honeypot = {"code": 404, "error": "Token not found"}

        def host_parado(cenario: Cenario) -> None:
            cenario.status_honeypot = 429
            cenario.honeypot = {"erro": "limite"}

        def erro_de_rede(cenario: Cenario) -> None:
            cenario.status_honeypot = 500
            cenario.honeypot = {"erro": "interno"}

        def sem_is_honeypot(cenario: Cenario) -> None:
            del cenario.honeypot["honeypotResult"]

        def sem_simulation_success(cenario: Cenario) -> None:
            del cenario.honeypot["simulationSuccess"]

        casos = {
            "sem cobertura 404": sem_cobertura,
            "host parado": host_parado,
            "erro de rede": erro_de_rede,
            "simulacao sem is_honeypot": sem_is_honeypot,
            "simulacao sem simulationSuccess": sem_simulation_success,
        }
        for nome, ajustar in casos.items():
            with self.subTest(nome):
                cenario = cenario_sem_cannot_sell_all()
                ajustar(cenario)
                self.assert_nv_por_cannot_sell_all(self.rodar(cenario))

    def test_ausente_em_rede_sem_honeypot_vira_nao_verificado(self):
        resultado = self.rodar(cenario_sem_cannot_sell_all("arbitrum"))
        self.assertIn(gate.ROTULO_SEM_COBERTURA_HONEYPOT, resultado["rotulos"])
        self.assert_nv_por_cannot_sell_all(resultado)

    def test_ausente_com_falha_interna_do_g4_vira_nao_verificado(self):
        with mock.patch.dict(gate.ETAPAS, {"G4": mock.Mock(side_effect=RuntimeError("quebrou"))}):
            resultado = self.rodar(cenario_sem_cannot_sell_all())
        self.assertIn(gate.NV_ERRO_INTERNO, resultado["nao_verificado"])
        self.assert_nv_por_cannot_sell_all(resultado)

    def test_cannot_sell_all_1_continua_vetando_com_simulacao_ok(self):
        for modo in gate.MODOS:
            with self.subTest(modo=modo):
                cenario = Cenario()
                cenario.goplus["cannot_sell_all"] = "1"
                resultado = self.rodar(cenario, modo)
                self.assertIs(resultado["etapas"]["G3"]["brutos"]["simulacao_honeypot_ok"], True)
                self.assertIn(gate.G_GOPLUS_CANNOT_SELL_ALL, resultado["vetos"])
                self.assertEqual(resultado["veredito"], gate.VEREDITO_VETO)

    def test_presente_e_zero_nao_gera_rotulo_nem_tolerancia(self):
        resultado = self.rodar(Cenario())
        g3 = resultado["etapas"]["G3"]
        self.assertEqual(g3["brutos"]["campos_ausentes_tolerados"], [])
        self.assertNotIn(gate.ROTULO_CANNOT_SELL_ALL_SEM_DADO, resultado["rotulos"])

    def test_saida_sem_vocabulario_proibido(self):
        self.assert_sem_vocabulario_proibido(self.rodar(cenario_sem_cannot_sell_all(), gate.MODO_INVESTIGAR))


def cenario_lp_nft(pares_brutos: List[Dict[str, Any]], lp_holders: Optional[Any] = None, dex: Optional[List[Dict[str, Any]]] = None) -> Cenario:
    cenario = Cenario()
    cenario.pares_brutos = pares_brutos
    cenario.goplus["lp_holders"] = lp_so_nft() if lp_holders is None else lp_holders
    if dex is not None:
        cenario.goplus["dex"] = dex
    return cenario


class TesteM4LpV2SoPosicoesNft(CasoDecisoes):
    def assert_nv_por_lp(self, resultado: Dict[str, Any], v2_maior_par: Optional[bool], motivo: str) -> None:
        g3 = resultado["etapas"]["G3"]
        self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertIn(gate.NV_GOPLUS_CAMPOS_NULOS, resultado["nao_verificado"])
        self.assertIn("lp_holders", g3["brutos"]["campos_nulos"])
        avaliacao = g3["brutos"]["lp_v2_sem_avaliacao"]
        self.assertIs(avaliacao["todas_posicoes_nft"], True)
        self.assertEqual(avaliacao["v2_maior_par"], v2_maior_par)
        self.assertEqual(avaliacao["motivo"], f"{gate.MOTIVO_LP_NAO_AVALIADO} ({gate.MOTIVO_LP_COM_NFT_ABAIXO_DO_MINIMO}); {motivo}")
        self.assertEqual(avaliacao["efeito"], gate.NV_GOPLUS_CAMPOS_NULOS)
        self.assertNotIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, resultado["rotulos"])

    def test_v2_maior_par_com_lp_so_nft_vira_nao_verificado(self):
        cenario = cenario_lp_nft([par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, versao="v2")])
        self.assert_nv_por_lp(self.rodar(cenario), True, gate.MOTIVO_LP_V2_MAIOR_PAR)

    def test_v2_empatado_com_o_maior_conta_como_maior(self):
        cenario = cenario_lp_nft(
            [
                par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, versao="v3"),
                par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR_2, versao="v2"),
            ]
        )
        self.assert_nv_por_lp(self.rodar(cenario), True, gate.MOTIVO_LP_V2_MAIOR_PAR)

    def test_v2_menor_que_o_maior_par_ganha_rotulo(self):
        cenario = cenario_lp_nft(
            [
                par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=LIQ_COTACAO_ARB_HONESTA, versao="v3"),
                par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR_2, versao="v2"),
            ]
        )
        resultado = self.rodar(cenario)
        g3 = resultado["etapas"]["G3"]
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertNotIn("lp_holders", g3["brutos"]["campos_nulos"])
        self.assertIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, g3["rotulos"])
        self.assertIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, resultado["rotulos"])
        avaliacao = g3["brutos"]["lp_v2_sem_avaliacao"]
        self.assertIs(avaliacao["v2_maior_par"], False)
        self.assertEqual(avaliacao["motivo"], f"{gate.MOTIVO_LP_NAO_AVALIADO} ({gate.MOTIVO_LP_COM_NFT_ABAIXO_DO_MINIMO}); {gate.MOTIVO_LP_V2_MENOR}")
        self.assertEqual(avaliacao["efeito"], gate.ROTULO_LP_V2_SEM_AVALIACAO)
        self.assertEqual(avaliacao["regra"], "nv_se_v2_maior_par_e_lp_nao_avaliado")

    def test_v2_so_no_liquidity_type_do_goplus_vira_nao_verificado(self):
        cenario = cenario_lp_nft(
            [par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, versao="v3")],
            dex=[{"liquidity_type": "UniV2", "name": "UniswapV2", "liquidity": "1000", "pair": ENDERECO_PAR_2}],
        )
        resultado = self.rodar(cenario)
        self.assert_nv_por_lp(resultado, None, gate.MOTIVO_LP_V2_SO_NO_GOPLUS)
        self.assertEqual(resultado["etapas"]["G3"]["brutos"]["lp_v2_sem_avaliacao"]["n_pares_v2_dexscreener"], 0)

    def test_v2_sem_liquidez_reportada_vira_nao_verificado(self):
        par_v2 = par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR_2, versao="v2")
        del par_v2["liquidity"]["usd"]
        cenario = cenario_lp_nft([par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=LIQ_COTACAO_ARB_HONESTA, versao="v3"), par_v2])
        self.assert_nv_por_lp(self.rodar(cenario), None, gate.MOTIVO_LP_V2_SEM_REPORTADA)

    def test_lp_holders_vazio_ou_ausente_com_v2_continua_como_antes(self):
        for nome, lp_holders in (("vazio", []), ("ausente", None)):
            with self.subTest(nome):
                cenario = cenario_lp_nft(
                    [
                        par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=LIQ_COTACAO_ARB_HONESTA, versao="v3"),
                        par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR_2, versao="v2"),
                    ],
                    lp_holders=[],
                )
                if lp_holders is None:
                    del cenario.goplus["lp_holders"]
                resultado = self.rodar(cenario)
                g3 = resultado["etapas"]["G3"]
                self.assertIn("lp_holders", g3["brutos"]["campos_nulos"])
                self.assertNotIn("lp_v2_sem_avaliacao", g3["brutos"])
                self.assertNotIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, resultado["rotulos"])

    def test_lp_com_nft_e_so_queima_ou_trava_entra_na_regra(self):
        casos = {
            "queima minima": {"address": "0x000000000000000000000000000000000000dead", "percent": "0.0001", "is_locked": 0},
            "trava minima": {"address": "0x9999999999999999999999999999999999999902", "percent": "0.0001", "is_locked": 1},
        }
        for nome, entrada in casos.items():
            with self.subTest(nome):
                cenario = cenario_lp_nft([par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, versao="v2")], lp_holders=lp_so_nft() + [entrada])
                resultado = self.rodar(cenario)
                self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO, resultado["vetos"] + resultado["nao_verificado"])
                g3 = resultado["etapas"]["G3"]
                self.assertIn("lp_holders", g3["brutos"]["campos_nulos"])
                self.assertIs(g3["brutos"]["lp_v2_sem_avaliacao"]["v2_maior_par"], True)
                self.assertIs(g3["brutos"]["lp_v2_sem_avaliacao"]["todas_posicoes_nft"], False)

    def test_lp_so_queimado_sem_nft_continua_aprovado(self):
        lista = [{"address": "0x000000000000000000000000000000000000dead", "percent": "0.95", "is_locked": 0}]
        cenario = cenario_lp_nft([par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, versao="v2")], lp_holders=lista)
        resultado = self.rodar_com_protocolo(cenario, protocolo_com(lp_holders_top_n=1))
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertNotIn("lp_v2_sem_avaliacao", resultado["etapas"]["G3"]["brutos"])

    def test_lp_com_nft_e_poeira_destravada_avaliavel_entra_na_regra(self):
        lista = lp_so_nft() + [{"address": "0x9999999999999999999999999999999999999902", "percent": "0.01", "is_locked": 0}]
        cenario = cenario_lp_nft([par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, versao="v2")], lp_holders=lista)
        resultado = self.rodar(cenario)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO, resultado["vetos"] + resultado["nao_verificado"])
        g3 = resultado["etapas"]["G3"]
        self.assertIn("lp_holders", g3["brutos"]["campos_nulos"])
        self.assertIs(g3["brutos"]["lp_v2_sem_avaliacao"]["v2_maior_par"], True)
        self.assertIs(g3["brutos"]["lp_v2_cobertura_fungivel"]["atinge_minimo"], False)
        self.assertNotIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, resultado["rotulos"])

    def test_pool_so_v3_com_lp_nft_nao_entra_na_regra(self):
        cenario = cenario_lp_nft([par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, versao="v3")])
        resultado = self.rodar(cenario)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertNotIn("lp_v2_sem_avaliacao", resultado["etapas"]["G3"]["brutos"])
        self.assertNotIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, resultado["rotulos"])

    def test_saida_sem_vocabulario_proibido(self):
        cenario = cenario_lp_nft([par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, versao="v2")])
        self.assert_sem_vocabulario_proibido(self.rodar(cenario, gate.MODO_INVESTIGAR))


def estado_llama_de(protocolos: List[Dict[str, Any]]) -> Dict[str, Any]:
    completos = []
    for indice, protocolo in enumerate(protocolos):
        completos.append(dict({"id": str(500 + indice), "gecko_id": GECKO_ID_CENARIO, "deprecated": False, "rugged": False, "deadFrom": None}, **protocolo))
    estados = fundamentos.estados_por_token({"protocolos": completos, "pais": {}, "lite": {}})
    return estados["por_gecko_id"][GECKO_ID_CENARIO]


class TesteP1ProtocoloMorto(CasoDecisoes):
    def g2(self, protocolos: List[Dict[str, Any]]) -> Dict[str, Any]:
        resultado = self.rodar(Cenario(), gate.MODO_INVESTIGAR, estado_llama=estado_llama_de(protocolos))
        return resultado["etapas"]["G2"]

    def test_um_de_dois_descontinuado_nao_veta(self):
        g2 = self.g2([{"deprecated": True}, {}])
        self.assertNotIn(gate.G_PROTOCOLO_MORTO, g2["vetos"])
        self.assertEqual(g2["estado"], gate.ESTADO_OK)
        self.assertEqual(g2["brutos"]["n_protocolos"], 2)
        self.assertEqual(g2["brutos"]["n_deprecated"], 1)
        self.assertEqual(g2["brutos"]["regra_protocolo_morto"], "deprecated_ou_deadfrom_em_todos_rugged_em_qualquer")

    def test_dead_from_em_um_de_dois_nao_veta(self):
        g2 = self.g2([{"deadFrom": "2026-10-01"}, {}])
        self.assertNotIn(gate.G_PROTOCOLO_MORTO, g2["vetos"])
        self.assertEqual(g2["brutos"]["n_dead"], 1)

    def test_rugged_em_um_de_dois_veta(self):
        g2 = self.g2([{"rugged": True}, {}])
        self.assertIn(gate.G_PROTOCOLO_MORTO, g2["vetos"])

    def test_descontinuado_ou_dead_from_em_todos_veta(self):
        for nome, protocolos in (
            ("deprecated em todos", [{"deprecated": True}, {"deprecated": True}]),
            ("deadFrom em todos", [{"deadFrom": "2026-09-01"}, {"deadFrom": "2026-10-01"}]),
            ("um so descontinuado", [{"deprecated": True}]),
        ):
            with self.subTest(nome):
                self.assertIn(gate.G_PROTOCOLO_MORTO, self.g2(protocolos)["vetos"])

    def test_todos_mortos_por_motivos_diferentes_veta(self):
        g2 = self.g2([{"deprecated": True}, {"deadFrom": "2024-01-01"}])
        self.assertIn(gate.G_PROTOCOLO_MORTO, g2["vetos"])
        self.assertTrue(g2["brutos"]["morto_em_todos"])
        self.assertEqual((g2["brutos"]["n_deprecated"], g2["brutos"]["n_dead"]), (1, 1))

    def test_estado_do_token_une_protocolos_do_gecko_id_e_do_endereco(self):
        chave = f"ethereum:{ENDERECO_TOKEN}"
        estados = fundamentos.estados_por_token(
            {
                "protocolos": [
                    {"id": "a", "gecko_id": GECKO_ID_CENARIO, "address": ENDERECO_TOKEN, "deprecated": True},
                    {"id": "b", "gecko_id": GECKO_ID_CENARIO},
                ],
                "pais": {},
                "lite": {},
            }
        )
        self.assertTrue(estados["por_asset_key"][chave]["deprecated"])
        estado = fundamentos.estado_do_membro(estados, {"asset_key": chave, "gecko_id": GECKO_ID_CENARIO, "contratos": {"ethereum": ENDERECO_TOKEN}})
        self.assertEqual(estado["defillama_ids"], ["a", "b"])
        self.assertFalse(estado["morto_em_todos"])
        g2 = self.rodar(Cenario(), gate.MODO_INVESTIGAR, estado_llama=estado)["etapas"]["G2"]
        self.assertNotIn(gate.G_PROTOCOLO_MORTO, g2["vetos"])
        self.assertIsNone(fundamentos.estado_do_token(estados, "outro-token", ["ethereum:0x" + "12" * 20]))

    def test_descoberta_para_no_g2_so_quando_a_regra_veta(self):
        aprovado = self.rodar(Cenario(), estado_llama=estado_llama_de([{"deprecated": True}, {}]))
        self.assertEqual(aprovado["veredito"], gate.VEREDITO_APROVADO, aprovado["vetos"] + aprovado["nao_verificado"])
        vetado = self.rodar(Cenario(), estado_llama=estado_llama_de([{"rugged": True}, {}]))
        self.assertEqual(vetado["vetos"], [gate.G_PROTOCOLO_MORTO])
        self.assertEqual(vetado["etapas"]["G3"]["estado"], gate.ESTADO_NAO_EXECUTADO)


class TesteParametrosDoProtocolo(CasoDecisoes):
    def assert_configuracao_invalida(self, protocolo: Dict[str, Any]) -> None:
        with self.assertRaises(ValueError):
            gate.validar_protocolo_do_gate(protocolo)
        with self.assertRaises(ValueError):
            gate.contexto_de_membro(Cenario().membro(), gate.MODO_DESCOBRIR, protocolo)
        with self.assertRaises(ValueError):
            gate.contexto_de_snapshot({"asset_key": f"ethereum:{ENDERECO_TOKEN}"}, protocolo)
        contexto = Cenario().contexto()
        contexto["limiares"] = dict(protocolo.get("gate") or {})
        with self.assertRaises(ValueError):
            gate.executar_gate(self.cliente_de([]), contexto, {"goplus": 1})

    def test_protocolo_atual_tem_os_valores_suportados(self):
        gate.validar_protocolo_do_gate(PROTOCOLO)
        self.assertEqual(gate.contexto_de_snapshot({"asset_key": f"ethereum:{ENDERECO_TOKEN}"}, PROTOCOLO)["limiares"]["liq_inflada_fracao_material"], 0.1)
        for nome, suportado in gate.REGRAS_DE_TEXTO_DO_GATE.items():
            self.assertEqual(PROTOCOLO["gate"][nome], suportado, nome)
        self.assertEqual(
            gate.REGRAS_DE_TEXTO_DO_GATE,
            {
                "cannot_sell_all_ausente": "nv_sem_simulacao_ok",
                "lp_v2_sem_avaliacao": "nv_se_v2_maior_par_e_lp_nao_avaliado",
                "lp_cobertura_com_nft": "so_queimadas_ou_travadas_e_soma_ate_100_mais_tolerancia",
                "lp_cobertura_sem_nft": "consistencia_top_n_lista_cheia_e_soma_ate_100_mais_tolerancia",
                "liq_inflada_conjunto": "soma_das_fracoes_contra_fracao_material",
                "honeypot_so_heuristica": "nv_com_simulacao_ok_e_taxas_no_limite",
                "reavaliacao_nv_rede": "uma_vez_no_fim_do_gate_e_na_retomada_sem_host_parado",
                "nv_reavaliaveis": "rede_sem_allowlist_derivados_de_rede_e_goplus_code_2_ou_5000",
                "protocolo_morto": "deprecated_ou_deadfrom_em_todos_rugged_em_qualquer",
            },
        )
        self.assertIn("liq_inflada_fracao_material", gate.LIMIARES_OBRIGATORIOS)
        self.assertIn("lp_fungivel_cobertura_min_pct", gate.LIMIARES_OBRIGATORIOS)
        self.assertIn("lp_lista_tolerancia_pct", gate.LIMIARES_OBRIGATORIOS)

    def test_regra_de_texto_ausente_ou_diferente_e_erro_de_configuracao(self):
        for nome in gate.REGRAS_DE_TEXTO_DO_GATE:
            for descricao, conteudo in (
                ("ausente", REMOVER),
                ("nulo", None),
                ("outro valor", "sempre_nv"),
                ("maiusculas", gate.REGRAS_DE_TEXTO_DO_GATE[nome].upper()),
                ("com espaco", gate.REGRAS_DE_TEXTO_DO_GATE[nome] + " "),
                ("lista", [gate.REGRAS_DE_TEXTO_DO_GATE[nome]]),
            ):
                with self.subTest(chave=nome, caso=descricao):
                    self.assert_configuracao_invalida(protocolo_com(**{nome: conteudo}))

    def test_fracao_material_obrigatoria_e_entre_zero_e_um(self):
        for descricao, conteudo in (("ausente", REMOVER), ("nulo", None), ("texto", "abc"), ("zero", 0), ("negativa", -0.1), ("acima de um", 1.01), ("booleano", True)):
            with self.subTest(descricao):
                self.assert_configuracao_invalida(protocolo_com(liq_inflada_fracao_material=conteudo))
        for conteudo in (1, 0.5, "0.25"):
            with self.subTest(conteudo=conteudo):
                gate.validar_protocolo_do_gate(protocolo_com(liq_inflada_fracao_material=conteudo))

    def test_rotulos_novos_seguem_o_padrao(self):
        novos = (gate.ROTULO_PAR_INFLADO_FORA_DA_SOMA, gate.ROTULO_RAZAO_ALTA_SEM_VERSAO, gate.ROTULO_CANNOT_SELL_ALL_SEM_DADO, gate.ROTULO_LP_V2_SEM_AVALIACAO)
        self.assertEqual(len(set(novos)), len(novos))
        for rotulo in novos:
            self.assertRegex(rotulo, re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)+$"))
            self.assertEqual(linguagem.ocorrencias_proibidas(rotulo), [])
        self.assertIn("sem_dado", gate.ROTULO_CANNOT_SELL_ALL_SEM_DADO)
        self.assertEqual(gate.ROTULO_LP_V2_SEM_AVALIACAO, "lp_v2_sem_avaliacao")


class TesteMaterialidadeNoMercado(unittest.TestCase):
    def pares(self, *reportadas: Optional[float]) -> List[Dict[str, Any]]:
        return [{"endereco_par": endereco_par(indice), "liq_usd": reportada} for indice, reportada in enumerate(reportadas)]

    def test_maior_fracao_e_empate(self):
        resultado = mercado.materialidade_dos_pares(self.pares(900.0, 100.0, 99.0, 900.0), 0.1)
        self.assertEqual(resultado["soma_reportada_usd"], 1999.0)
        self.assertEqual(resultado["maior_reportada_usd"], 900.0)
        self.assertEqual([par["maior_por_reportada"] for par in resultado["pares"]], [True, False, False, True])
        self.assertEqual([par["material"] for par in resultado["pares"]], [True, False, False, True])

    def test_fracao_no_limiar_e_material(self):
        resultado = mercado.materialidade_dos_pares(self.pares(900_000.0, 100_000.0), 0.1)
        self.assertEqual(resultado["pares"][1]["fracao_da_reportada"], 0.1)
        self.assertIs(resultado["pares"][1]["material"], True)

    def test_fracao_no_limiar_com_arredondamento_de_ponto_flutuante_e_material(self):
        resultado = mercado.materialidade_dos_pares(self.pares(90_000.45, 10_000.05), 0.1)
        self.assertLess(resultado["pares"][1]["fracao_da_reportada"], 0.1)
        self.assertIs(resultado["pares"][1]["material"], True)
        abaixo = mercado.materialidade_dos_pares(self.pares(90_000.46, 9_999.99), 0.1)
        self.assertIs(abaixo["pares"][1]["material"], False)

    def test_reportada_ausente_fica_sem_dado_e_fora_da_soma(self):
        resultado = mercado.materialidade_dos_pares(self.pares(None, 50.0), 0.1)
        self.assertEqual(resultado["n_pares_com_reportada"], 1)
        self.assertEqual(resultado["soma_reportada_usd"], 50.0)
        self.assertEqual(resultado["pares"][0], {"endereco_par": endereco_par(0), "reportada": None, "fracao_da_reportada": None, "maior_por_reportada": None, "material": None})
        self.assertIs(resultado["pares"][1]["material"], True)

    def test_sem_reportada_nenhuma(self):
        resultado = mercado.materialidade_dos_pares(self.pares(None), 0.1)
        self.assertIsNone(resultado["soma_reportada_usd"])
        self.assertIsNone(resultado["pares"][0]["material"])

    def test_razao_alta_sem_versao(self):
        self.assertTrue(mercado.razao_alta_sem_versao({"versao": None, "razao": 4.0}, 3.0))
        self.assertFalse(mercado.razao_alta_sem_versao({"versao": None, "razao": 3.0}, 3.0))
        self.assertFalse(mercado.razao_alta_sem_versao({"versao": None, "razao": None}, 3.0))
        self.assertFalse(mercado.razao_alta_sem_versao({"versao": "v2", "razao": 40.0}, 3.0))
        self.assertFalse(mercado.razao_alta_sem_versao({"versao": "v3", "razao": 40.0}, 3.0))


if __name__ == "__main__":
    unittest.main()
