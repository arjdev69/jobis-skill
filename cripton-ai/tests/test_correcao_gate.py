from __future__ import annotations

import json
import unittest
from typing import Any, Dict, Iterable, List, Optional
from unittest import mock

from apoio import carregar_fixture, resposta_fixture
from test_decisoes_gate import REMOVER, protocolo_com
from test_decisoes_gate_c import CasoGateC, cenario_lp, destravada, queimada, sourcify_nao_verificado, travada, url_goplus, url_sourcify
from test_gate import (
    CODIGO_CONTRATO,
    ENDERECO_ADMIN,
    ENDERECO_DEPLOYER,
    ENDERECO_IMPLEMENTACAO,
    ENDERECO_PAR,
    ENDERECO_TOKEN,
    CasoGate,
    Cenario,
    abi_palavra_endereco,
    abi_uint,
    par_dex,
    resposta_rpc,
)

import comum
import gate
import http_util
import linguagem
import onchain

ENDERECO_QUEIMA = "0x000000000000000000000000000000000000dead"
HOST_GOPLUS = "api.gopluslabs.io"
POSICAO_NFT = {"address": "0x" + "8" * 40, "percent": "0.1", "is_locked": 0, "NFT_list": [{"NFT_id": "1", "amount": "1"}]}
MENSAGEM_COM_URL = "limit exceeded, veja https://rpc-golpe.example/upgrade"


def resposta_rpc_com_erro(rede: str, metodo: str, params: List[Any], codigo: Any, mensagem: Any, indice_rpc: int = 0) -> Dict[str, Any]:
    url = comum.REDES[rede]["rpcs"][indice_rpc]
    dados = {"jsonrpc": "2.0", "id": 1, "error": {"code": codigo, "message": mensagem}}
    return resposta_fixture(url, dados, metodo="POST", corpo=onchain.corpo_rpc(metodo, params))


def respostas_proxy_com_owner_em_erro(rede: str, erros_por_rpc: Iterable[tuple]) -> List[Dict[str, Any]]:
    alvo = ENDERECO_TOKEN.lower()
    respostas = [
        resposta_rpc(rede, "eth_getStorageAt", [alvo, onchain.SLOT_ADMIN_EIP1967, "latest"], abi_palavra_endereco(ENDERECO_ADMIN)),
        resposta_rpc(rede, "eth_getStorageAt", [alvo, onchain.SLOT_IMPLEMENTACAO_EIP1967, "latest"], abi_palavra_endereco(ENDERECO_IMPLEMENTACAO)),
        resposta_rpc(rede, "eth_getCode", [ENDERECO_ADMIN, "latest"], CODIGO_CONTRATO),
    ]
    parametros_owner = [{"to": ENDERECO_ADMIN, "data": onchain.SELETOR_DONO}, "latest"]
    for indice_rpc, (codigo, mensagem) in enumerate(erros_por_rpc):
        respostas.append(resposta_rpc_com_erro(rede, "eth_call", parametros_owner, codigo, mensagem, indice_rpc=indice_rpc))
    return respostas


def cenario_proxy_com_owner_em_erro(rede: str, erros_por_rpc: Iterable[tuple]) -> Cenario:
    cenario = Cenario(rede=rede)
    cenario.goplus["is_proxy"] = "1"
    cenario.extras = respostas_proxy_com_owner_em_erro(rede, erros_por_rpc)
    return cenario


class TesteProxyComErroJsonRpc(CasoGate):
    def assert_nao_aprovado_por_erro_no_owner(self, resultado: Dict[str, Any], codigo_esperado: Optional[int]) -> None:
        self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertIn(gate.NV_PROXY_ADMIN_DESCONHECIDO, resultado["nao_verificado"])
        self.assertNotIn(gate.G_PROXY_ADMIN_EOA, resultado["vetos"])
        proxy = resultado["etapas"]["G3"]["brutos"]["proxy"]
        self.assertIsNone(proxy["controle_eoa"])
        if codigo_esperado is None:
            self.assertEqual(proxy["erro_rpc"][0]["tipo"], "rede")
            self.assertEqual(proxy["erro_rpc"][0]["erro"], "HostParado")
            return
        self.assertEqual(proxy["erro_rpc"][0]["codigo"], codigo_esperado)
        self.assertIs(proxy["erro_rpc"][0]["revertido"], False)

    def test_owner_com_limite_jsonrpc_para_o_host_e_nao_aprova_na_descoberta(self):
        for codigo, mensagem in ((-32005, "limit exceeded"), (-32029, "too many"), (-32000, "rate limit reached, execution reverted")):
            with self.subTest(codigo=codigo):
                resultado = self.rodar(cenario_proxy_com_owner_em_erro("ethereum", [(codigo, mensagem)]))
                self.assert_nao_aprovado_por_erro_no_owner(resultado, None)

    def test_owner_com_erro_interno_ou_no_sem_cabecalho_nao_aprova(self):
        for codigo, mensagem in ((-32603, "internal error"), (-32000, "header not found")):
            with self.subTest(codigo=codigo, mensagem=mensagem):
                resultado = self.rodar(cenario_proxy_com_owner_em_erro("ethereum", [(codigo, mensagem)]))
                self.assert_nao_aprovado_por_erro_no_owner(resultado, codigo)

    def test_owner_com_erro_jsonrpc_requer_explicacao_no_investigar(self):
        resultado = self.rodar(cenario_proxy_com_owner_em_erro("ethereum", [(-32005, "limit exceeded")]), gate.MODO_INVESTIGAR)
        self.assertIn(gate.R_PROXY_ADMIN_DESCONHECIDO, resultado["requer_explicacao"])
        self.assertNotIn(gate.R_PROXY_ADMIN_EOA, resultado["requer_explicacao"])
        self.assertIsNone(resultado["etapas"]["G3"]["brutos"]["proxy"]["controle_eoa"])

    def test_arbitrum_com_os_dois_rpcs_em_limite_nao_aprova(self):
        resultado = self.rodar(cenario_proxy_com_owner_em_erro("arbitrum", [(-32005, "limit exceeded"), (-32005, "limit exceeded")]))
        self.assert_nao_aprovado_por_erro_no_owner(resultado, None)
        self.assertEqual(len(resultado["etapas"]["G3"]["brutos"]["proxy"]["erro_rpc"]), 2)

    def test_arbitrum_com_revert_em_um_rpc_e_limite_no_outro_nao_aprova(self):
        resultado = self.rodar(cenario_proxy_com_owner_em_erro("arbitrum", [(3, "execution reverted"), (-32005, "limit exceeded")]))
        self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO)
        self.assertIn(gate.NV_PROXY_ADMIN_DESCONHECIDO, resultado["nao_verificado"])

    def test_revert_de_fato_continua_como_admin_sem_dono(self):
        casos = ((3, "execution reverted"), (-32000, "execution reverted"), (-32000, "Execution Reverted: Ownable"), (3, None))
        for codigo, mensagem in casos:
            with self.subTest(codigo=codigo, mensagem=mensagem):
                resultado = self.rodar(cenario_proxy_com_owner_em_erro("ethereum", [(codigo, mensagem)]))
                self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])
                self.assertFalse(resultado["etapas"]["G3"]["brutos"]["proxy"]["controle_eoa"])

    def test_falha_jsonrpc_nao_guarda_o_texto_da_mensagem(self):
        resultado = self.rodar(cenario_proxy_com_owner_em_erro("ethereum", [(-32603, MENSAGEM_COM_URL)]))
        texto = json.dumps(resultado, ensure_ascii=False)
        self.assertNotIn("rpc-golpe.example", texto)
        self.assertNotIn("limit exceeded", texto)


class TesteSoRevertido(CasoGate):
    def chamar_owner(self, rede: str, erros_por_rpc: Iterable[tuple]) -> onchain.ErroOnchain:
        parametros = [{"to": ENDERECO_ADMIN, "data": onchain.SELETOR_DONO}, "latest"]
        respostas = [resposta_rpc_com_erro(rede, "eth_call", parametros, codigo, mensagem, indice_rpc=indice) for indice, (codigo, mensagem) in enumerate(erros_por_rpc)]
        with self.assertRaises(onchain.ErroOnchain) as capturado:
            onchain.chamar(self.cliente_de(respostas), rede, "eth_call", parametros)
        return capturado.exception

    def test_so_revertido_exige_revert_em_todas_as_falhas(self):
        self.assertTrue(self.chamar_owner("arbitrum", [(3, "execution reverted"), (-32000, "execution reverted")]).so_revertido)
        self.assertFalse(self.chamar_owner("arbitrum", [(3, "execution reverted"), (-32005, "limit exceeded")]).so_revertido)
        self.assertFalse(self.chamar_owner("arbitrum", [(-32005, "limit exceeded"), (-32005, "limit exceeded")]).so_revertido)
        self.assertFalse(self.chamar_owner("ethereum", [(-32603, "internal error")]).so_revertido)
        self.assertFalse(self.chamar_owner("ethereum", [("3", 12345)]).so_revertido)

    def test_falha_registra_tipo_codigo_e_revertido(self):
        erro = self.chamar_owner("arbitrum", [(-32603, "internal error: execution reverted"), (3, "execution reverted")])
        self.assertEqual([falha["tipo"] for falha in erro.falhas], ["rpc", "rpc"])
        self.assertEqual([falha["codigo"] for falha in erro.falhas], [-32603, 3])
        self.assertEqual([falha["revertido"] for falha in erro.falhas], [False, True])
        erro = self.chamar_owner("arbitrum", [(-32005, "limit exceeded"), (3, "execution reverted")])
        self.assertEqual([falha["tipo"] for falha in erro.falhas], ["rede", "rpc"])
        self.assertFalse(erro.so_revertido)

    def test_dono_contrato_propaga_erro_que_nao_e_revert(self):
        parametros = [{"to": ENDERECO_ADMIN, "data": onchain.SELETOR_DONO}, "latest"]
        cliente = self.cliente_de([resposta_rpc_com_erro("ethereum", "eth_call", parametros, -32005, "limit exceeded")])
        with self.assertRaises(onchain.ErroOnchain):
            onchain.dono_contrato(cliente, "ethereum", ENDERECO_ADMIN)
        cliente = self.cliente_de([resposta_rpc_com_erro("ethereum", "eth_call", parametros, 3, "execution reverted")])
        self.assertIsNone(onchain.dono_contrato(cliente, "ethereum", ENDERECO_ADMIN))

    def test_ler_token_registra_limite_como_nao_revertido(self):
        alvo = ENDERECO_TOKEN.lower()
        respostas = [
            resposta_rpc("ethereum", "eth_getCode", [alvo, "latest"], CODIGO_CONTRATO),
            resposta_rpc_com_erro("ethereum", "eth_call", [{"to": alvo, "data": onchain.SELETOR_NOME}, "latest"], -32603, "internal error"),
            resposta_rpc_com_erro("ethereum", "eth_call", [{"to": alvo, "data": onchain.SELETOR_SIMBOLO}, "latest"], 3, "execution reverted"),
            resposta_rpc("ethereum", "eth_call", [{"to": alvo, "data": onchain.SELETOR_DECIMAIS}, "latest"], abi_uint(18)),
        ]
        token = onchain.ler_token(self.cliente_de(respostas), "ethereum", ENDERECO_TOKEN)
        self.assertEqual(token["falhas"], [{"campo": "name", "so_revertido": False}, {"campo": "symbol", "so_revertido": True}])
        self.assertIsNone(token["name"])
        self.assertEqual(token["decimals"], 18)

    def test_ler_token_com_limite_jsonrpc_para_o_host_sem_revert(self):
        alvo = ENDERECO_TOKEN.lower()
        respostas = [
            resposta_rpc("ethereum", "eth_getCode", [alvo, "latest"], CODIGO_CONTRATO),
            resposta_rpc_com_erro("ethereum", "eth_call", [{"to": alvo, "data": onchain.SELETOR_NOME}, "latest"], -32005, "limit exceeded"),
        ]
        token = onchain.ler_token(self.cliente_de(respostas), "ethereum", ENDERECO_TOKEN)
        self.assertEqual([falha["so_revertido"] for falha in token["falhas"]], [False, False, False])
        self.assertIsNone(token["name"])
        self.assertIsNone(token["decimals"])


def cenario_pool_v2(lp_holders: Any) -> Cenario:
    cenario = Cenario()
    cenario.pares_brutos = [par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, versao="v2")]
    cenario.goplus["lp_holders"] = lp_holders
    return cenario


class TesteG3SemPercentual(CasoGate):
    def assert_nao_verificado_por(self, resultado: Dict[str, Any], campo: str) -> None:
        self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertIn(gate.NV_GOPLUS_CAMPOS_NULOS, resultado["nao_verificado"])
        self.assertIn(campo, resultado["etapas"]["G3"]["brutos"]["campos_nulos"])

    def test_pool_v2_com_lp_holders_vazio_nao_verificado(self):
        self.assert_nao_verificado_por(self.rodar(cenario_pool_v2([])), "lp_holders")

    def test_pool_v2_com_lp_sem_percentual_numerico_nao_verificado(self):
        casos = {
            "sem percent": [{"address": ENDERECO_DEPLOYER, "is_contract": 0, "is_locked": 0}],
            "percent abc": [{"address": ENDERECO_DEPLOYER, "percent": "abc", "is_locked": 0}],
            "um valido e um sem percent": [
                {"address": "0x9999999999999999999999999999999999999902", "percent": "0.01", "is_locked": 0},
                {"address": ENDERECO_DEPLOYER, "is_locked": 0},
            ],
        }
        for nome, lista in casos.items():
            with self.subTest(nome):
                self.assert_nao_verificado_por(self.rodar(cenario_pool_v2(lista)), "lp_holders")

    def test_lp_sem_percentual_em_queima_trava_ou_nft_segue_o_caminho_m4(self):
        lista = [
            {"address": ENDERECO_QUEIMA, "is_locked": 0},
            {"address": ENDERECO_DEPLOYER, "is_locked": 1},
            {"address": "0x9999999999999999999999999999999999999902", "percent": "0.01", "is_locked": 0},
        ]
        resultado = self.rodar(cenario_pool_v2(lista))
        g3 = resultado["etapas"]["G3"]["brutos"]
        self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertEqual(g3["lp_v2_cobertura_fungivel"]["caso"], "percentual_invalido")
        self.assertEqual(g3["lp_v2_cobertura_fungivel"]["n_fungiveis_sem_percentual_valido"], 2)
        self.assertEqual(g3["lp_v2_sem_avaliacao"]["efeito"], gate.NV_GOPLUS_CAMPOS_NULOS)
        com_v2_menor = cenario_pool_v2(lista)
        com_v2_menor.pares_brutos = [
            par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=304.3, versao="v3"),
            par_dex("ethereum", ENDERECO_TOKEN, "0x2222222222222222222222222222222222222223", versao="v2"),
        ]
        resultado = self.rodar(com_v2_menor)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertNotIn("lp_holders", resultado["etapas"]["G3"]["brutos"]["campos_nulos"])
        self.assertIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, resultado["rotulos"])
        com_nft = lista + [{"address": ENDERECO_ADMIN, "is_locked": 0, "NFT_list": [{"NFT_id": "1"}]}]
        resultado = self.rodar(cenario_pool_v2(com_nft))
        g3 = resultado["etapas"]["G3"]["brutos"]
        self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertIsNone(g3["lp_v2_cobertura_fungivel"]["cobertura_fungivel_pct"])
        self.assertEqual(g3["lp_v2_cobertura_fungivel"]["n_fungiveis_sem_percentual_valido"], 2)
        self.assertEqual(g3["lp_v2_sem_avaliacao"]["efeito"], gate.NV_GOPLUS_CAMPOS_NULOS)

    def test_lp_holders_vazio_em_pool_so_v3_continua_aprovado(self):
        cenario = Cenario()
        cenario.goplus["lp_holders"] = []
        resultado = self.rodar(cenario)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])

    def test_pool_v2_com_lp_destravado_continua_vetado(self):
        resultado = self.rodar(cenario_pool_v2([{"address": ENDERECO_DEPLOYER, "percent": "0.97", "is_locked": 0}]))
        self.assertIn(gate.G_LP_DESTRAVADO, resultado["vetos"])

    def test_holders_sem_percentual_numerico_nao_verificado(self):
        for nome, percentual in (("sem percent", None), ("percent abc", "abc"), ("percent vazio", "")):
            with self.subTest(nome):
                cenario = Cenario()
                for holder in cenario.goplus["holders"]:
                    if percentual is None:
                        holder.pop("percent", None)
                    else:
                        holder["percent"] = percentual
                self.assert_nao_verificado_por(self.rodar(cenario), "holders")

    def test_holder_sem_percentual_em_queima_trava_ou_lp_nao_vira_nao_verificado(self):
        cenario = Cenario()
        cenario.goplus["holders"][0] = {"address": ENDERECO_QUEIMA, "is_locked": 0}
        cenario.goplus["holders"][1] = {"address": ENDERECO_DEPLOYER, "is_locked": 1}
        cenario.goplus["holders"][2] = {"address": ENDERECO_PAR, "is_locked": 0}
        resultado = self.rodar(cenario)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])

    def test_holder_concentrado_com_outro_sem_percentual_continua_vetado(self):
        cenario = Cenario()
        cenario.goplus["holders"] = [{"address": ENDERECO_DEPLOYER, "percent": "0.9"}, {"address": "0x" + "8" * 40}]
        resultado = self.rodar(cenario)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_VETO)
        self.assertIn(gate.G_CONCENTRACAO, resultado["vetos"])
        self.assertIn("holders", resultado["etapas"]["G3"]["brutos"]["campos_nulos"])

    def test_honeypot_with_same_creator_ausente_nao_verificado(self):
        for nome, ajustar in (("ausente", lambda goplus: goplus.pop("honeypot_with_same_creator")), ("vazio", lambda goplus: goplus.update(honeypot_with_same_creator=""))):
            with self.subTest(nome):
                cenario = Cenario()
                ajustar(cenario.goplus)
                self.assert_nao_verificado_por(self.rodar(cenario), "honeypot_with_same_creator")

    def test_token_limpo_continua_aprovado(self):
        resultado = self.rodar(Cenario())
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertEqual(resultado["etapas"]["G3"]["brutos"]["campos_nulos"], [])

    def test_fixtures_de_goplus_do_repositorio_trazem_a_flag_obrigatoria(self):
        for arquivo in ("goplus_limpo.json", "goplus_tipo_usdt.json", "goplus_tipo_honeypot.json"):
            self.assertIn("honeypot_with_same_creator", carregar_fixture("gate", arquivo), arquivo)


class TesteLimiteJsonRpc(unittest.TestCase):
    URL_RPC = "https://ethereum-rpc.publicnode.com"

    def erro(self, codigo: Any, mensagem: str) -> Dict[str, Any]:
        corpo: Dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "error": {"message": mensagem}}
        if codigo is not None:
            corpo["error"]["code"] = codigo
        return corpo

    def test_codigos_e_mensagem_de_limite_jsonrpc_contam_como_limite(self):
        for corpo in (self.erro(-32005, "request limit reached"), self.erro(-32029, "too many"), self.erro(-32000, "Rate limit exceeded")):
            with self.subTest(corpo=corpo):
                self.assertTrue(http_util.eh_limite("rpc", 200, corpo))
        for corpo in (self.erro(-32603, "internal error"), self.erro(3, "execution reverted"), {"jsonrpc": "2.0", "id": 1, "result": "0x"}):
            with self.subTest(corpo=corpo):
                self.assertFalse(http_util.eh_limite("rpc", 200, corpo))

    def test_dois_limites_jsonrpc_seguidos_param_o_host(self):
        esperas: List[float] = []
        cliente = http_util.Cliente(usar_cache=False, guardar_bruto=False, dormir=esperas.append)
        cliente._aguardar_vez = lambda _chave: None
        cliente._executar = lambda _metodo, _url, _corpo, _timeout: (200, json.dumps(self.erro(-32005, "limit")).encode("utf-8"))
        with self.assertRaises(http_util.HostParado):
            cliente.post_json(self.URL_RPC, onchain.corpo_rpc("eth_call", []))
        estatisticas = cliente.estatisticas()["ethereum-rpc.publicnode.com"]
        self.assertEqual(estatisticas["limites_jsonrpc"], 2)
        self.assertTrue(estatisticas["parado"])
        self.assertEqual(len(esperas), 1)

    def test_erro_de_limite_ou_interno_com_revert_na_mensagem_nao_e_revert(self):
        for codigo in (-32005, -32029, -32603, 429):
            with self.subTest(codigo=codigo):
                self.assertFalse(onchain._erro_rpc_e_revert(self.erro(codigo, "limit hit while executing; execution reverted")["error"]))
        for codigo, mensagem in ((3, "x"), (-32000, "execution reverted"), (-32015, "VM execution error: revert"), (None, "execution reverted")):
            with self.subTest(codigo=codigo):
                self.assertTrue(onchain._erro_rpc_e_revert(self.erro(codigo, mensagem)["error"]))


def passo_goplus(cenario: Cenario, code: int) -> Dict[str, Any]:
    if code == 1:
        return {"status": 200, "dados": {"code": 1, "message": "OK", "result": {cenario.endereco: cenario.goplus}}}
    return {"status": 200, "dados": {"code": code, "message": "erro", "result": {}}}


def goplus_em_sequencia(cenario: Cenario, passos: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    url = url_goplus(cenario)
    return [dict(resposta, sequencia=passos) if resposta["url"] == url else resposta for resposta in cenario.respostas()]


class TesteCodeTransitorioDoGoplusGuardadoNoCache(CasoGateC):
    def cliente_com_cache(self, respostas: List[Dict[str, Any]]) -> Any:
        cliente = self.cliente_de(respostas)
        cliente.usar_cache = True
        return cliente

    def esvaziar_cache(self) -> None:
        for arquivo in self.dados.glob("cache/*/*.json.gz"):
            arquivo.unlink()

    def cache_gravado_pela_versao_anterior(self) -> Any:
        return mock.patch.object(http_util, "CODES_GOPLUS_FORA_DO_CACHE", frozenset())

    def consultas_ao_goplus(self, cliente: Any) -> Dict[str, int]:
        estatisticas = cliente.estatisticas().get(HOST_GOPLUS, {})
        return {"rede": estatisticas.get("chamadas", 0), "cache": estatisticas.get("cache", 0)}

    def test_reavaliacao_no_mesmo_processo_consulta_o_goplus_de_novo(self):
        for code, origem in ((2, "goplus_code_2"), (5000, "goplus_code_5000")):
            with self.subTest(code=code):
                self.esvaziar_cache()
                cenario = Cenario()
                cliente = self.cliente_com_cache(goplus_em_sequencia(cenario, [passo_goplus(cenario, code), passo_goplus(cenario, 1)]))
                orcamento = {"goplus": 25}
                with self.cache_gravado_pela_versao_anterior():
                    primeira = self.rodar(cenario, cliente=cliente, orcamento=orcamento)
                self.assertEqual(primeira["nao_verificado"], [gate.NV_GOPLUS_CODIGO])
                self.assertEqual(primeira["nv_transitorios"], {gate.NV_GOPLUS_CODIGO: origem})
                segunda = self.rodar(cenario, cliente=cliente, orcamento=orcamento)
                self.assertEqual(segunda["veredito"], gate.VEREDITO_APROVADO, segunda["vetos"] + segunda["nao_verificado"])
                self.assertEqual(segunda["etapas"]["G3"]["brutos"]["code"], 1)
                self.assertEqual(segunda["etapas"]["G3"]["brutos"]["code_do_cache_descartado"], code)
                self.assertEqual(segunda["chamadas"]["goplus"], 1)
                self.assertEqual(self.consultas_ao_goplus(cliente), {"rede": 2, "cache": 1})
                self.assertEqual(orcamento["goplus"], 23)

    def test_retomada_em_processo_novo_no_mesmo_dia_consulta_o_goplus_de_novo(self):
        cenario = Cenario()
        primeiro_processo = self.cliente_com_cache(goplus_em_sequencia(cenario, [passo_goplus(cenario, 2)]))
        with self.cache_gravado_pela_versao_anterior():
            primeira = self.rodar(cenario, cliente=primeiro_processo)
        self.assertEqual(primeira["nv_transitorios"], {gate.NV_GOPLUS_CODIGO: "goplus_code_2"})
        processo_novo = self.cliente_com_cache(goplus_em_sequencia(cenario, [passo_goplus(cenario, 1)]))
        retomada = self.rodar(cenario, cliente=processo_novo)
        self.assertEqual(retomada["veredito"], gate.VEREDITO_APROVADO, retomada["vetos"] + retomada["nao_verificado"])
        self.assertEqual(self.consultas_ao_goplus(processo_novo), {"rede": 1, "cache": 1})

    def test_sourcify_sem_verificacao_com_code_2_recupera_na_reavaliacao(self):
        cenario = Cenario()
        sourcify_nao_verificado(cenario, "404")
        cliente = self.cliente_com_cache(goplus_em_sequencia(cenario, [passo_goplus(cenario, 2), passo_goplus(cenario, 1)]))
        with self.cache_gravado_pela_versao_anterior():
            primeira = self.rodar(cenario, cliente=cliente)
        self.assertEqual(primeira["nv_transitorios"], {gate.NV_SOURCIFY: "goplus_sem_resposta", gate.NV_GOPLUS_CODIGO: "goplus_code_2"})
        segunda = self.rodar(cenario, cliente=cliente)
        self.assertEqual(segunda["veredito"], gate.VEREDITO_APROVADO, segunda["vetos"] + segunda["nao_verificado"])
        self.assertEqual(segunda["etapas"]["G5"]["brutos"]["prova_codigo"], "goplus is_open_source")

    def test_code_1_do_cache_nao_gasta_nova_consulta(self):
        cenario = Cenario()
        cliente = self.cliente_com_cache(cenario.respostas())
        orcamento = {"goplus": 25}
        primeira = self.rodar(cenario, cliente=cliente, orcamento=orcamento)
        segunda = self.rodar(cenario, cliente=cliente, orcamento=orcamento)
        self.assertEqual(primeira["veredito"], gate.VEREDITO_APROVADO)
        self.assertEqual(segunda["veredito"], gate.VEREDITO_APROVADO)
        self.assertEqual(segunda["chamadas"]["goplus"], 0)
        self.assertNotIn("code_do_cache_descartado", segunda["etapas"]["G3"]["brutos"])
        self.assertEqual(self.consultas_ao_goplus(cliente), {"rede": 1, "cache": 1})
        self.assertEqual(orcamento["goplus"], 24)

    def test_code_fora_da_g3e_lido_do_cache_nao_e_consultado_de_novo(self):
        for code in (4011, 3):
            with self.subTest(code=code):
                self.esvaziar_cache()
                cenario = Cenario()
                cliente = self.cliente_com_cache(goplus_em_sequencia(cenario, [passo_goplus(cenario, code), passo_goplus(cenario, 1)]))
                self.rodar(cenario, cliente=cliente)
                segunda = self.rodar(cenario, cliente=cliente)
                self.assertEqual(segunda["nao_verificado"], [gate.NV_GOPLUS_CODIGO])
                self.assertEqual(segunda["etapas"]["G3"]["brutos"]["code"], code)
                self.assertEqual(segunda["nv_transitorios"], {})
                self.assertEqual(self.consultas_ao_goplus(cliente), {"rede": 1, "cache": 1})

    def test_nova_consulta_com_falha_de_rede_gasta_o_orcamento_e_fica_nv_de_rede(self):
        cenario = Cenario()
        indisponivel = {"status": 503, "dados": {"message": "indisponivel"}}
        cliente = self.cliente_com_cache(goplus_em_sequencia(cenario, [passo_goplus(cenario, 5000), indisponivel]))
        orcamento = {"goplus": 25}
        with self.cache_gravado_pela_versao_anterior():
            self.rodar(cenario, cliente=cliente, orcamento=orcamento)
        segunda = self.rodar(cenario, cliente=cliente, orcamento=orcamento)
        self.assertEqual(segunda["nao_verificado"], [gate.NV_ERRO_REDE])
        self.assertEqual(segunda["etapas"]["G3"]["brutos"]["erro_http"]["status"], 503)
        self.assertEqual(segunda["nv_transitorios"], {})
        self.assertEqual(orcamento["goplus"], 23)

    def test_orcamento_zerado_nao_le_o_cache_nem_consulta_de_novo(self):
        cenario = Cenario()
        cliente = self.cliente_com_cache(goplus_em_sequencia(cenario, [passo_goplus(cenario, 2), passo_goplus(cenario, 1)]))
        orcamento = {"goplus": 1}
        with self.cache_gravado_pela_versao_anterior():
            self.rodar(cenario, cliente=cliente, orcamento=orcamento)
        segunda = self.rodar(cenario, cliente=cliente, orcamento=orcamento)
        self.assertEqual(segunda["nao_verificado"], [gate.NV_GOPLUS_ORCAMENTO])
        self.assertEqual(self.consultas_ao_goplus(cliente), {"rede": 1, "cache": 0})


class TesteG3cSourcifyForaDaAllowlistComGoplusSemResposta(CasoGateC):
    def test_goplus_sem_resposta_nao_torna_transitorio_o_sourcify_fora_da_allowlist(self):
        cenario = Cenario()
        recusa_do_sourcify = http_util.HostNaoPermitido("host fora da allowlist deste comando: sourcify.dev")
        falhas_do_goplus = {
            "erro http": (http_util.ErroHttp(502, url_goplus(cenario), "bad gateway"), gate.NV_ERRO_REDE),
            "host parado": (http_util.HostParado(HOST_GOPLUS), gate.NV_GOPLUS_LIMITE),
        }
        for nome, (falha, codigo_do_g3) in falhas_do_goplus.items():
            with self.subTest(nome):
                resultado = self.rodar_com_falhas(cenario, {url_sourcify(cenario): recusa_do_sourcify, url_goplus(cenario): falha})
                self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_SOURCIFY, codigo_do_g3]))
                self.assertEqual(resultado["nv_transitorios"], {})
        cenario.envelope_goplus = {"code": 2, "message": "erro", "result": {}}
        com_code_2 = self.rodar_com_falhas(cenario, {url_sourcify(cenario): recusa_do_sourcify})
        self.assertEqual(sorted(com_code_2["nao_verificado"]), sorted([gate.NV_SOURCIFY, gate.NV_GOPLUS_CODIGO]))
        self.assertEqual(com_code_2["nv_transitorios"], {gate.NV_GOPLUS_CODIGO: "goplus_code_2"})


class TesteMotivoDoLpV2NaoAvaliado(CasoGateC):
    TRECHOS = {
        "com_nft_abaixo": "com posição NFT, as entradas fungíveis queimadas ou travadas somam menos que lp_fungivel_cobertura_min_pct",
        "com_nft_percentual": "com posição NFT, há entrada fungível com percentual desconhecido",
        "sem_nft_percentual": "sem posição NFT, há entrada com percentual desconhecido",
        "total_desconhecido": "sem posição NFT e sem lp_holder_count válido, a soma da lista fica abaixo de 100 menos lp_lista_tolerancia_pct",
        "lista_completa": "sem posição NFT e com a lista completa, a soma da lista fica abaixo de 100 menos lp_lista_tolerancia_pct",
        "teto": "sem posição NFT, a lista fica inconsistente com lp_holder_count",
        "fora": "sem posição NFT, um holder de LP fora da lista poderia ter lp_destravado_max_pct ou mais",
    }

    def motivo(self, resultado: Dict[str, Any]) -> str:
        return resultado["etapas"]["G3"]["brutos"]["lp_v2_sem_avaliacao"]["motivo"]

    def assert_so_o_trecho(self, motivo: str, *esperados: str) -> None:
        for nome, trecho in self.TRECHOS.items():
            if nome in esperados:
                self.assertIn(trecho, motivo)
            else:
                self.assertNotIn(trecho, motivo)
        self.assertEqual(linguagem.ocorrencias_proibidas(motivo), [])

    def test_lista_consistente_com_holder_fora_no_limite_nao_e_chamada_de_inconsistente(self):
        resultado = self.rodar_com_protocolo(cenario_lp([queimada("0.5")], total=3), protocolo_com(lp_holders_top_n=1))
        self.assertIs(self.cobertura(resultado)["atinge_minimo"], True)
        self.assert_caminho_m4(resultado)
        self.assert_so_o_trecho(self.motivo(resultado), "fora")
        self.assertNotIn("inconsistente", self.motivo(resultado))
        self.assertTrue(self.motivo(resultado).endswith("; " + gate.MOTIVO_LP_V2_MAIOR_PAR))

    def test_cada_caso_tem_o_seu_motivo(self):
        casos = {
            "com_nft_abaixo": ([POSICAO_NFT, queimada("0.49")], REMOVER),
            "com_nft_percentual": ([POSICAO_NFT, travada(1, "1.5")], REMOVER),
            "sem_nft_percentual": ([queimada("0.9"), travada(1, "1.5")], 2),
            "total_desconhecido": ([queimada("0.6"), travada(1, "0.2")], REMOVER),
            "lista_completa": ([queimada("0.6"), travada(1, "0.2")], 2),
            "teto": ([destravada(1, "0.000001")], 3509),
        }
        for nome, (lista, total) in casos.items():
            with self.subTest(nome):
                resultado = self.rodar(cenario_lp(lista, total))
                self.assert_caminho_m4(resultado)
                self.assert_so_o_trecho(self.motivo(resultado), nome)

    def test_teto_abaixo_e_holder_fora_no_limite_aparecem_juntos(self):
        resultado = self.rodar_com_protocolo(cenario_lp([travada(1, "0.3")], total=2), protocolo_com(lp_destravado_max_pct=10))
        cobertura = self.cobertura(resultado)
        self.assertIs(cobertura["atinge_minimo"], False)
        self.assertIs(cobertura["maximo_fora_atinge_limite_destravado"], True)
        self.assert_so_o_trecho(self.motivo(resultado), "teto", "fora")

    def test_motivo_com_v2_menor_par_mantem_a_razao_da_lista(self):
        resultado = self.rodar(cenario_lp([queimada("0.5")], total=3, v2_maior=False))
        self.assert_caminho_m4(resultado, v2_maior=False)
        self.assert_so_o_trecho(self.motivo(resultado), "fora")
        self.assertTrue(self.motivo(resultado).endswith("; " + gate.MOTIVO_LP_V2_MENOR))


if __name__ == "__main__":
    unittest.main()
