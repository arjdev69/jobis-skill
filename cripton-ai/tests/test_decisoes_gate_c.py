from __future__ import annotations

import copy
import json
from typing import Any, Dict, List, Optional
from unittest import mock

from test_decisoes_gate import REMOVER, CasoDecisoes, lp_so_nft, protocolo_com
from test_decisoes_gate_b import trocar_resposta
from test_gate import ENDERECO_PAR, ENDERECO_PAR_2, ENDERECO_TOKEN, PROTOCOLO, Cenario, par_dex

import gate
import http_util
import linguagem

ENDERECO_QUEIMA = "0x000000000000000000000000000000000000dead"
ENDERECO_ZERO = "0x0000000000000000000000000000000000000000"
LIQ_COTACAO_ARB_HONESTA = 304.3
CODIGOS_DE_REDE = {gate.NV_ERRO_REDE, gate.NV_HOST_PARADO, gate.NV_GOPLUS_LIMITE}
LISTA_TIPO_VIN = ("0.02", "0.015", "0.01", "0.008", "0.007", "0.006", "0.005", "0.004", "0.003", "0.003")
POEIRA = "0.000001"
REGRAS_NOVAS = {
    "lp_v2_sem_avaliacao": "nv_se_v2_maior_par_e_lp_nao_avaliado",
    "lp_cobertura_com_nft": "so_queimadas_ou_travadas_e_soma_ate_100_mais_tolerancia",
    "lp_cobertura_sem_nft": "consistencia_top_n_lista_cheia_e_soma_ate_100_mais_tolerancia",
    "reavaliacao_nv_rede": "uma_vez_no_fim_do_gate_e_na_retomada_sem_host_parado",
    "nv_reavaliaveis": "rede_sem_allowlist_derivados_de_rede_e_goplus_code_2_ou_5000",
}
VALORES_DA_RODADA_ANTERIOR = {
    "lp_v2_sem_avaliacao": "nv_se_v2_maior_par_e_cobertura_fungivel_abaixo_do_minimo",
    "reavaliacao_nv_rede": "uma_vez_no_fim_do_gate_e_na_retomada",
}


def endereco_lp(indice: int) -> str:
    return "0x" + "9" * 38 + f"{indice:02x}"


def queimada(percent: str, endereco: str = ENDERECO_QUEIMA) -> Dict[str, Any]:
    return {"address": endereco, "percent": percent, "is_locked": 0}


def travada(indice: int, percent: Optional[str]) -> Dict[str, Any]:
    entrada: Dict[str, Any] = {"address": endereco_lp(indice), "is_locked": 1}
    if percent is not None:
        entrada["percent"] = percent
    return entrada


def destravada(indice: int, percent: Optional[str]) -> Dict[str, Any]:
    entrada: Dict[str, Any] = {"address": endereco_lp(indice), "is_locked": 0}
    if percent is not None:
        entrada["percent"] = percent
    return entrada


def lista_tipo_vin() -> List[Dict[str, Any]]:
    return [destravada(indice, percent) for indice, percent in enumerate(LISTA_TIPO_VIN)]


def cenario_lp(lp_holders: List[Dict[str, Any]], total: Any = REMOVER, v2_maior: bool = True) -> Cenario:
    cenario = Cenario()
    if v2_maior:
        cenario.pares_brutos = [par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, versao="v2")]
    else:
        cenario.pares_brutos = [
            par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=LIQ_COTACAO_ARB_HONESTA, versao="v3"),
            par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR_2, versao="v2"),
        ]
    cenario.goplus["lp_holders"] = lp_holders
    if total is REMOVER:
        cenario.goplus.pop("lp_holder_count", None)
    else:
        cenario.goplus["lp_holder_count"] = total
    return cenario


class ClienteComFalha:
    def __init__(self, cliente: Any, falhas: Dict[str, BaseException]):
        self._cliente = cliente
        self._falhas = falhas

    def get_json(self, url: str, **opcoes: Any) -> Any:
        if url in self._falhas:
            raise self._falhas[url]
        return self._cliente.get_json(url, **opcoes)

    def __getattr__(self, nome: str) -> Any:
        return getattr(self._cliente, nome)


class CasoGateC(CasoDecisoes):
    def cobertura(self, resultado: Dict[str, Any]) -> Dict[str, Any]:
        return resultado["etapas"]["G3"]["brutos"]["lp_v2_cobertura_fungivel"]

    def assert_avaliada(self, resultado: Dict[str, Any]) -> None:
        g3 = resultado["etapas"]["G3"]["brutos"]
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertIs(self.cobertura(resultado)["avaliado"], True)
        self.assertIs(self.cobertura(resultado)["atinge_minimo"], True)
        self.assertEqual(self.cobertura(resultado)["efeito"], gate.EFEITO_LP_AVALIADO_PELOS_FUNGIVEIS)
        self.assertNotIn("lp_v2_sem_avaliacao", g3)
        self.assertNotIn("lp_holders", g3["campos_nulos"])
        self.assertNotIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, resultado["rotulos"])

    def assert_caminho_m4(self, resultado: Dict[str, Any], v2_maior: bool = True) -> None:
        g3 = resultado["etapas"]["G3"]["brutos"]
        self.assertIs(self.cobertura(resultado)["avaliado"], False)
        self.assertIn("lp_v2_sem_avaliacao", g3)
        self.assertEqual(g3["lp_v2_sem_avaliacao"]["regra"], REGRAS_NOVAS["lp_v2_sem_avaliacao"])
        if v2_maior:
            self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO, resultado["vetos"] + resultado["nao_verificado"])
            self.assertIn(gate.NV_GOPLUS_CAMPOS_NULOS, resultado["nao_verificado"])
            self.assertIn("lp_holders", g3["campos_nulos"])
            self.assertEqual(self.cobertura(resultado)["efeito"], gate.NV_GOPLUS_CAMPOS_NULOS)
            self.assertNotIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, resultado["rotulos"])
        else:
            self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])
            self.assertNotIn("lp_holders", g3["campos_nulos"])
            self.assertEqual(self.cobertura(resultado)["efeito"], gate.ROTULO_LP_V2_SEM_AVALIACAO)
            self.assertIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, resultado["rotulos"])

    def rodar_com_falhas(self, cenario: Cenario, falhas: Dict[str, BaseException], modo: str = gate.MODO_DESCOBRIR, orcamento: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        cliente = ClienteComFalha(self.cliente_de(cenario.respostas()), falhas)
        return self.rodar(cenario, modo, orcamento=orcamento, cliente=cliente)

    def rodar_com_status(self, cenario: Cenario, status_por_url: Dict[str, int], modo: str = gate.MODO_DESCOBRIR) -> Dict[str, Any]:
        respostas = cenario.respostas()
        for url, status in status_por_url.items():
            respostas = trocar_resposta(respostas, url, {"message": "indisponivel"}, status)
        return self.rodar(cenario, modo, cliente=self.cliente_de(respostas))

    def assert_contrato_nv_transitorios(self, resultado: Dict[str, Any]) -> None:
        transitorios = resultado["nv_transitorios"]
        self.assertIsInstance(transitorios, dict)
        for codigo, origem in transitorios.items():
            self.assertIsInstance(codigo, str)
            self.assertIsInstance(origem, str)
            self.assertIn(codigo, resultado["nao_verificado"])
            self.assertNotIn(codigo, CODIGOS_DE_REDE)
        if resultado["veredito"] != gate.VEREDITO_NAO_VERIFICADO:
            self.assertEqual(transitorios, {})


def url_goplus(cenario: Cenario) -> str:
    return gate.url_goplus(cenario.rede, cenario.endereco)


def url_honeypot(cenario: Cenario) -> str:
    return gate.url_honeypot(cenario.rede, cenario.endereco)


def url_sourcify(cenario: Cenario) -> str:
    return gate.url_sourcify(cenario.rede, cenario.endereco)


def sourcify_nao_verificado(cenario: Cenario, forma: str) -> None:
    if forma == "404":
        cenario.status_sourcify = 404
        cenario.sourcify = {"error": "not found"}
    else:
        cenario.sourcify = dict(cenario.sourcify, match=None, creationMatch=None, runtimeMatch=None)


class TesteNvTransitoriosSempreNoResultado(CasoGateC):
    def test_chave_existe_e_fica_vazia_em_aprovado(self):
        resultado = self.rodar(Cenario())
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO)
        self.assertEqual(resultado["nv_transitorios"], {})

    def test_chave_existe_e_fica_vazia_em_veto_mesmo_com_nv_derivado_de_rede(self):
        cenario = Cenario()
        cenario.pares_brutos = [par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, compras=80, vendas=0)]
        sourcify_nao_verificado(cenario, "404")
        resultado = self.rodar_com_status(cenario, {url_goplus(cenario): 500}, gate.MODO_INVESTIGAR)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_VETO)
        self.assertIn(gate.G_SO_COMPRAS, resultado["vetos"])
        self.assertIn(gate.NV_SOURCIFY, resultado["nao_verificado"])
        self.assertIn(gate.NV_ERRO_REDE, resultado["nao_verificado"])
        self.assertEqual(resultado["nv_transitorios"], {})

    def test_chave_vazia_em_veto_da_descoberta(self):
        cenario = Cenario()
        cenario.honeypot["simulationSuccess"] = False
        resultado = self.rodar(cenario)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_VETO)
        self.assertEqual(resultado["nv_transitorios"], {})

    def test_nao_verificado_sem_origem_de_rede_tem_dict_vazio(self):
        cenario = Cenario()
        cenario.goplus["is_honeypot"] = ""
        resultado = self.rodar(cenario)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO)
        self.assertEqual(resultado["nv_transitorios"], {})

    def test_falha_so_de_rede_nao_entra_no_dict(self):
        cenario = Cenario()
        resultado = self.rodar_com_status(cenario, {url_goplus(cenario): 503})
        self.assertEqual(resultado["nao_verificado"], [gate.NV_ERRO_REDE])
        self.assertEqual(resultado["nv_transitorios"], {})


class TesteG3cSourcifySemRespostaPorRede(CasoGateC):
    def test_sourcify_com_erro_http_e_goplus_fechado_e_transitorio(self):
        cenario = Cenario()
        cenario.goplus["is_open_source"] = "0"
        resultado = self.rodar_com_status(cenario, {url_sourcify(cenario): 503})
        self.assertEqual(resultado["nao_verificado"], [gate.NV_SOURCIFY])
        self.assertEqual(resultado["nv_transitorios"], {gate.NV_SOURCIFY: "sourcify_sem_resposta_por_rede"})
        self.assert_contrato_nv_transitorios(resultado)

    def test_sourcify_parado_e_goplus_fechado_e_transitorio(self):
        cenario = Cenario()
        cenario.goplus["is_open_source"] = "0"
        resultado = self.rodar_com_status(cenario, {url_sourcify(cenario): 429})
        self.assertEqual(resultado["etapas"]["G5"]["brutos"]["erro_http"]["tipo"], "HostParado")
        self.assertEqual(resultado["nao_verificado"], [gate.NV_SOURCIFY])
        self.assertEqual(resultado["nv_transitorios"], {gate.NV_SOURCIFY: "sourcify_sem_resposta_por_rede"})

    def test_sourcify_com_erro_http_e_goplus_sem_resposta_fica_com_a_origem_do_sourcify(self):
        cenario = Cenario()
        resultado = self.rodar_com_status(cenario, {url_sourcify(cenario): 503, url_goplus(cenario): 502})
        self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_SOURCIFY, gate.NV_ERRO_REDE]))
        self.assertEqual(resultado["nv_transitorios"], {gate.NV_SOURCIFY: "sourcify_sem_resposta_por_rede"})

    def test_sourcify_fora_da_allowlist_nao_e_transitorio(self):
        cenario = Cenario()
        cenario.goplus["is_open_source"] = "0"
        resultado = self.rodar_com_falhas(cenario, {url_sourcify(cenario): http_util.HostNaoPermitido("host fora da allowlist deste comando: sourcify.dev")})
        self.assertEqual(resultado["etapas"]["G5"]["brutos"]["erro_http"]["tipo"], "HostNaoPermitido")
        self.assertEqual(resultado["nao_verificado"], [gate.NV_SOURCIFY])
        self.assertEqual(resultado["nv_transitorios"], {})

    def test_sourcify_com_erro_e_goplus_aberto_aprova_sem_transitorio(self):
        cenario = Cenario()
        resultado = self.rodar_com_status(cenario, {url_sourcify(cenario): 503})
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO)
        self.assertEqual(resultado["etapas"]["G5"]["brutos"]["prova_codigo"], "goplus is_open_source")
        self.assertEqual(resultado["nv_transitorios"], {})

    def test_sourcify_respondendo_sem_verificacao_com_goplus_fechado_continua_vetando(self):
        cenario = Cenario()
        cenario.goplus["is_open_source"] = "0"
        sourcify_nao_verificado(cenario, "404")
        resultado = self.rodar(cenario)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_VETO)
        self.assertIn(gate.G_CODIGO_NAO_VERIFICADO, resultado["vetos"])
        self.assertEqual(resultado["nv_transitorios"], {})


class TesteG3cGoplusSemResposta(CasoGateC):
    def test_sourcify_sem_verificacao_e_goplus_com_falha_de_rede(self):
        for forma in ("404", "match nulo"):
            for status in (500, 503):
                with self.subTest(forma=forma, status=status):
                    cenario = Cenario()
                    sourcify_nao_verificado(cenario, forma)
                    resultado = self.rodar_com_status(cenario, {url_goplus(cenario): status})
                    self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_SOURCIFY, gate.NV_ERRO_REDE]))
                    self.assertEqual(resultado["nv_transitorios"], {gate.NV_SOURCIFY: "goplus_sem_resposta"})
                    self.assert_contrato_nv_transitorios(resultado)

    def test_sourcify_sem_verificacao_e_goplus_em_limite(self):
        cenario = Cenario()
        sourcify_nao_verificado(cenario, "404")
        limite_seguido = self.rodar_com_status(cenario, {url_goplus(cenario): 429})
        self.assertEqual(sorted(limite_seguido["nao_verificado"]), sorted([gate.NV_SOURCIFY, gate.NV_GOPLUS_LIMITE]))
        self.assertEqual(limite_seguido["nv_transitorios"], {gate.NV_SOURCIFY: "goplus_sem_resposta"})
        cenario.envelope_goplus = {"code": 4029, "message": "too many requests", "result": {}}
        codigo_de_limite = self.rodar(cenario)
        self.assertEqual(codigo_de_limite["nv_transitorios"], {gate.NV_SOURCIFY: "goplus_sem_resposta"})
        cenario_parado = Cenario()
        sourcify_nao_verificado(cenario_parado, "404")
        cliente = self.cliente_de(cenario_parado.respostas())
        cliente._parados["api.gopluslabs.io"] = True
        parado_antes = self.rodar(cenario_parado, cliente=cliente)
        self.assertEqual(parado_antes["etapas"]["G3"]["brutos"]["erro"], "host parado antes da chamada")
        self.assertEqual(parado_antes["nv_transitorios"], {gate.NV_SOURCIFY: "goplus_sem_resposta"})

    def test_sourcify_sem_verificacao_e_goplus_com_code_transitorio(self):
        for code, origem in ((2, "goplus_code_2"), (5000, "goplus_code_5000")):
            with self.subTest(code=code):
                cenario = Cenario()
                sourcify_nao_verificado(cenario, "404")
                cenario.envelope_goplus = {"code": code, "message": "erro", "result": {}}
                resultado = self.rodar(cenario)
                self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_SOURCIFY, gate.NV_GOPLUS_CODIGO]))
                self.assertEqual(resultado["nv_transitorios"], {gate.NV_SOURCIFY: "goplus_sem_resposta", gate.NV_GOPLUS_CODIGO: origem})
                self.assert_contrato_nv_transitorios(resultado)

    def test_vizinhos_que_nao_sao_derivados_de_rede(self):
        def orcamento_zerado(cenario: Cenario) -> Dict[str, Any]:
            return {"orcamento": {"goplus": 0}}

        def code_4011(cenario: Cenario) -> Dict[str, Any]:
            cenario.envelope_goplus = {"code": 4011, "message": "signature expired", "result": {}}
            return {}

        def code_sem_numero(cenario: Cenario) -> Dict[str, Any]:
            cenario.envelope_goplus = {"message": "erro", "result": {}}
            return {}

        def sem_endereco(cenario: Cenario) -> Dict[str, Any]:
            cenario.envelope_goplus = {"code": 1, "message": "OK", "result": {}}
            return {}

        casos = {
            "orcamento GoPlus": (orcamento_zerado, gate.NV_GOPLUS_ORCAMENTO),
            "code 4011": (code_4011, gate.NV_GOPLUS_CODIGO),
            "code ausente": (code_sem_numero, gate.NV_GOPLUS_CODIGO),
            "sem endereco": (sem_endereco, gate.NV_GOPLUS_SEM_ENDERECO),
        }
        for nome, (ajustar, codigo_g3) in casos.items():
            with self.subTest(nome):
                cenario = Cenario()
                sourcify_nao_verificado(cenario, "404")
                opcoes = ajustar(cenario)
                resultado = self.rodar(cenario, **opcoes)
                self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_SOURCIFY, codigo_g3]))
                self.assertEqual(resultado["nv_transitorios"], {})

    def test_falha_interna_do_g3_nao_e_derivada_de_rede(self):
        cenario = Cenario()
        sourcify_nao_verificado(cenario, "404")
        with mock.patch.dict(gate.ETAPAS, {"G3": mock.Mock(side_effect=RuntimeError("quebrou"))}):
            resultado = self.rodar(cenario)
        self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_SOURCIFY, gate.NV_ERRO_INTERNO]))
        self.assertEqual(resultado["nv_transitorios"], {})


def cenario_sem(*campos: str) -> Cenario:
    cenario = Cenario()
    for campo in campos:
        cenario.goplus.pop(campo, None)
    return cenario


class TesteG3cHoneypotSemRespostaPorRede(CasoGateC):
    def test_campos_que_o_honeypot_preencheria_com_falha_de_rede_no_g4(self):
        casos = {
            "cannot_sell_all": ("cannot_sell_all",),
            "taxas": ("buy_tax", "sell_tax"),
            "so a taxa de venda": ("sell_tax",),
            "os tres": ("cannot_sell_all", "buy_tax", "sell_tax"),
        }
        for nome, campos in casos.items():
            for status, codigo_g4 in ((500, gate.NV_ERRO_REDE), (502, gate.NV_ERRO_REDE), (429, gate.NV_HOST_PARADO)):
                with self.subTest(nome, status=status):
                    cenario = cenario_sem(*campos)
                    resultado = self.rodar_com_status(cenario, {url_honeypot(cenario): status})
                    self.assertEqual(sorted(resultado["etapas"]["G3"]["brutos"]["campos_nulos"]), sorted(campos))
                    self.assertEqual(sorted(resultado["nao_verificado"]), sorted([codigo_g4, gate.NV_GOPLUS_CAMPOS_NULOS]))
                    self.assertEqual(resultado["nv_transitorios"], {gate.NV_GOPLUS_CAMPOS_NULOS: "honeypot_sem_resposta_por_rede"})
                    self.assert_contrato_nv_transitorios(resultado)

    def test_outro_campo_nulo_junto_nao_e_derivado(self):
        casos = {
            "flag obrigatoria": cenario_sem("cannot_sell_all", "is_honeypot"),
            "holders": cenario_sem("cannot_sell_all", "holders"),
            "lp v2": cenario_sem("cannot_sell_all", "lp_holders"),
        }
        casos["lp v2"].pares_brutos = [par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, versao="v2")]
        for nome, cenario in casos.items():
            with self.subTest(nome):
                resultado = self.rodar_com_status(cenario, {url_honeypot(cenario): 500})
                nulos = resultado["etapas"]["G3"]["brutos"]["campos_nulos"]
                self.assertIn("cannot_sell_all", nulos)
                self.assertGreater(len(nulos), 1)
                self.assertIn(gate.NV_GOPLUS_CAMPOS_NULOS, resultado["nao_verificado"])
                self.assertEqual(resultado["nv_transitorios"], {})

    def test_g4_sem_falha_de_rede_nao_e_derivado(self):
        sem_cobertura = cenario_sem("cannot_sell_all")
        sem_cobertura.status_honeypot = 404
        sem_cobertura.honeypot = {"code": 404, "error": "Token not found"}
        resultado = self.rodar(sem_cobertura)
        self.assertEqual(resultado["nao_verificado"], [gate.NV_GOPLUS_CAMPOS_NULOS])
        self.assertEqual(resultado["nv_transitorios"], {})
        fora_da_allowlist = cenario_sem("cannot_sell_all")
        resultado = self.rodar_com_falhas(fora_da_allowlist, {url_honeypot(fora_da_allowlist): http_util.HostNaoPermitido("host fora da allowlist deste comando: api.honeypot.is")})
        self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_HOST_NAO_PERMITIDO, gate.NV_GOPLUS_CAMPOS_NULOS]))
        self.assertEqual(resultado["nv_transitorios"], {})
        rede_sem_honeypot = Cenario(rede="arbitrum")
        del rede_sem_honeypot.goplus["cannot_sell_all"]
        resultado = self.rodar(rede_sem_honeypot)
        self.assertEqual(resultado["nao_verificado"], [gate.NV_GOPLUS_CAMPOS_NULOS])
        self.assertEqual(resultado["nv_transitorios"], {})

    def test_honeypot_com_falha_e_goplus_completo_continua_so_de_rede(self):
        cenario = Cenario()
        resultado = self.rodar_com_status(cenario, {url_honeypot(cenario): 500})
        self.assertEqual(resultado["nao_verificado"], [gate.NV_ERRO_REDE])
        self.assertEqual(resultado["nv_transitorios"], {})

    def test_falhas_em_tres_provedores_juntam_as_origens(self):
        cenario = cenario_sem("cannot_sell_all")
        cenario.goplus["is_open_source"] = "0"
        resultado = self.rodar_com_status(cenario, {url_honeypot(cenario): 500, url_sourcify(cenario): 503})
        self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_SOURCIFY, gate.NV_ERRO_REDE, gate.NV_GOPLUS_CAMPOS_NULOS]))
        self.assertEqual(
            resultado["nv_transitorios"],
            {gate.NV_SOURCIFY: "sourcify_sem_resposta_por_rede", gate.NV_GOPLUS_CAMPOS_NULOS: "honeypot_sem_resposta_por_rede"},
        )


class TesteG3eCodigosTransitoriosDoGoplus(CasoGateC):
    def test_code_2_e_5000_sao_transitorios(self):
        for code, origem in ((2, "goplus_code_2"), (5000, "goplus_code_5000"), ("2", "goplus_code_2")):
            with self.subTest(code=code):
                cenario = Cenario()
                cenario.envelope_goplus = {"code": code, "message": "erro", "result": {}}
                resultado = self.rodar(cenario)
                self.assertEqual(resultado["nao_verificado"], [gate.NV_GOPLUS_CODIGO])
                self.assertEqual(resultado["nv_transitorios"], {gate.NV_GOPLUS_CODIGO: origem})
                self.assert_contrato_nv_transitorios(resultado)

    def test_outros_codes_nao_sao_transitorios(self):
        for code in (4011, 4012, 3, 0, -1, 2.5, None, "abc", True):
            with self.subTest(code=code):
                cenario = Cenario()
                cenario.envelope_goplus = {"code": code, "message": "erro", "result": {}}
                resultado = self.rodar(cenario)
                self.assertEqual(resultado["nao_verificado"], [gate.NV_GOPLUS_CODIGO])
                self.assertEqual(resultado["nv_transitorios"], {})

    def test_code_1_com_resultado_normal_aprova_sem_transitorio(self):
        resultado = self.rodar(Cenario())
        self.assertEqual(resultado["etapas"]["G3"]["brutos"]["code"], 1)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO)
        self.assertEqual(resultado["nv_transitorios"], {})

    def test_code_transitorio_com_outro_nv_mantem_so_a_origem_do_code(self):
        cenario = Cenario()
        cenario.envelope_goplus = {"code": 2, "message": "erro", "result": {}}
        cenario.honeypot = {"code": 404, "error": "Token not found"}
        cenario.status_honeypot = 404
        cenario.pares_brutos = [par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, vendas=1)]
        resultado = self.rodar(cenario)
        self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_VENDABILIDADE, gate.NV_GOPLUS_CODIGO]))
        self.assertEqual(resultado["nv_transitorios"], {gate.NV_GOPLUS_CODIGO: "goplus_code_2"})

    def test_origens_sem_vocabulario_proibido(self):
        origens = ["sourcify_sem_resposta_por_rede", "goplus_sem_resposta", "honeypot_sem_resposta_por_rede", "goplus_code_2", "goplus_code_5000"]
        self.assertEqual(linguagem.ocorrencias_proibidas("\n".join(origens)), [])


class TesteM4cCoberturaSoQueimadasOuTravadas(CasoGateC):
    def test_nft_com_49_queimado_e_1_destravado_segue_o_caminho_m4(self):
        lista = lp_so_nft() + [queimada("0.49"), destravada(1, "0.01")]
        for v2_maior in (True, False):
            with self.subTest(v2_maior=v2_maior):
                resultado = self.rodar(cenario_lp(lista, v2_maior=v2_maior))
                cobertura = self.cobertura(resultado)
                self.assertAlmostEqual(cobertura["cobertura_usada_pct"], 49.0, places=9)
                self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 50.0, places=9)
                self.assertIs(cobertura["atinge_minimo"], False)
                self.assert_caminho_m4(resultado, v2_maior)

    def test_nft_com_50_queimado_ou_travado_e_avaliado(self):
        casos = {
            "queimado": [queimada("0.5")],
            "queimado no endereco zero": [queimada("0.5", ENDERECO_ZERO)],
            "travado": [travada(1, "0.5")],
            "metade de cada": [queimada("0.25"), travada(1, "0.25")],
            "com destravado pequeno junto": [travada(1, "0.5"), destravada(2, "0.1")],
        }
        for nome, fungiveis in casos.items():
            with self.subTest(nome):
                resultado = self.rodar(cenario_lp(lp_so_nft() + fungiveis))
                self.assert_avaliada(resultado)
                self.assertAlmostEqual(self.cobertura(resultado)["cobertura_usada_pct"], 50.0, places=9)

    def test_acrescentar_destravado_nunca_troca_nv_por_aprovado(self):
        base = lp_so_nft() + [queimada("0.49")]
        self.assert_caminho_m4(self.rodar(cenario_lp(base)))
        for percent in ("0.000001", "0.01", "0.1", "0.4999"):
            with self.subTest(percent=percent):
                resultado = self.rodar(cenario_lp(base + [destravada(3, percent)]))
                self.assertNotEqual(resultado["veredito"], gate.VEREDITO_APROVADO)
                self.assertAlmostEqual(self.cobertura(resultado)["cobertura_usada_pct"], 49.0, places=9)
                self.assert_caminho_m4(resultado)

    def test_destravado_acima_do_limite_continua_vetando_com_cobertura_abaixo_e_acima_do_minimo(self):
        casos = {
            "abaixo do minimo": (lp_so_nft() + [destravada(1, "0.6")], False),
            "no limite e abaixo do minimo": (lp_so_nft() + [destravada(1, "0.5"), queimada("0.1")], False),
            "acima do minimo": (lp_so_nft() + [queimada("0.5"), destravada(1, "0.5")], True),
        }
        for nome, (lista, avaliado) in casos.items():
            for v2_maior in (True, False):
                with self.subTest(nome, v2_maior=v2_maior):
                    resultado = self.rodar(cenario_lp(lista, v2_maior=v2_maior))
                    self.assertEqual(resultado["veredito"], gate.VEREDITO_VETO)
                    self.assertIn(gate.G_LP_DESTRAVADO, resultado["vetos"])
                    self.assertIs(self.cobertura(resultado)["avaliado"], avaliado)

    def test_percentual_invalido_em_entrada_fungivel_torna_a_lista_desconhecida(self):
        casos = {
            "queimada sem percentual": {"address": ENDERECO_QUEIMA, "is_locked": 0},
            "travada acima de 100": travada(1, "1.5"),
            "destravada negativa": destravada(2, "-0.01"),
        }
        for nome, entrada in casos.items():
            with self.subTest(nome):
                resultado = self.rodar(cenario_lp(lp_so_nft() + [travada(3, "0.9"), entrada]))
                self.assertIsNone(self.cobertura(resultado)["cobertura_usada_pct"])
                self.assertIsNone(self.cobertura(resultado)["cobertura_fungivel_pct"])
                self.assertEqual(self.cobertura(resultado)["n_fungiveis_sem_percentual_valido"], 1)
                self.assert_caminho_m4(resultado)

    def test_brutos_registram_a_contagem_usada(self):
        resultado = self.rodar(cenario_lp(lp_so_nft() + [queimada("0.49"), destravada(1, "0.3")]))
        cobertura = self.cobertura(resultado)
        self.assertEqual(cobertura["regra"], REGRAS_NOVAS["lp_v2_sem_avaliacao"])
        self.assertEqual(cobertura["regra_cobertura"], "so_queimadas_ou_travadas_e_soma_ate_100_mais_tolerancia")
        self.assertEqual(cobertura["contagem"], "so_queimadas_ou_travadas")
        self.assertEqual(cobertura["n_fungiveis"], 2)
        self.assertEqual(cobertura["n_fungiveis_sem_percentual_valido"], 0)
        self.assertAlmostEqual(cobertura["cobertura_usada_pct"], 49.0, places=9)
        self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 79.0, places=9)
        self.assertEqual(cobertura["minimo_pct"], 50.0)
        self.assertIs(cobertura["atinge_minimo"], False)
        self.assertIs(cobertura["avaliado"], False)
        self.assertEqual(cobertura["efeito"], gate.NV_GOPLUS_CAMPOS_NULOS)
        self.assertEqual(resultado["etapas"]["G3"]["brutos"]["lp_v2_sem_avaliacao"]["efeito"], gate.NV_GOPLUS_CAMPOS_NULOS)

    def test_minimo_no_limite_exato_com_ruido_de_ponto_flutuante_e_avaliado(self):
        lista = lp_so_nft() + [queimada("0.013"), travada(1, "0.487")]
        resultado = self.rodar(cenario_lp(lista))
        self.assertLess(self.cobertura(resultado)["cobertura_usada_pct"], 50.0)
        self.assert_avaliada(resultado)


class TesteM4dConsistenciaPeloLimiteDoTopN(CasoGateC):
    def test_lista_tipo_vin_conta_como_avaliada(self):
        for total in (3509, "3509", 3509.0):
            with self.subTest(total=total):
                resultado = self.rodar(cenario_lp(lista_tipo_vin(), total=total))
                self.assert_avaliada(resultado)
                cobertura = self.cobertura(resultado)
                self.assertEqual(cobertura["caso"], "top_n")
                self.assertEqual(cobertura["total_lp_holders"], 3509)
                self.assertEqual(cobertura["n_fungiveis"], 10)
                self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 8.1, places=9)
                self.assertAlmostEqual(cobertura["menor_pct"], 0.3, places=9)
                self.assertAlmostEqual(cobertura["teto_pct"], 8.1 + 3499 * 0.3, places=6)
                self.assertAlmostEqual(cobertura["maximo_fora_pct"], 0.3, places=9)
                self.assertIs(cobertura["maximo_fora_atinge_limite_destravado"], False)

    def test_poeira_sozinha_segue_o_caminho_m4(self):
        for total in (1, 3509):
            for v2_maior in (True, False):
                with self.subTest(total=total, v2_maior=v2_maior):
                    resultado = self.rodar(cenario_lp([destravada(1, POEIRA)], total=total, v2_maior=v2_maior))
                    self.assert_caminho_m4(resultado, v2_maior)
                    self.assertEqual(self.cobertura(resultado)["caso"], "lista_completa" if total == 1 else "top_n")

    def test_lista_completa_soma_no_limite(self):
        casos = {
            "soma 100": (("0.6", "0.4"), True),
            "soma 99": (("0.59", "0.4"), True),
            "soma 99 com ruido de ponto flutuante": (("0.011", "0.979"), True),
            "soma 98,9": (("0.589", "0.4"), False),
        }
        for nome, (percentuais, avaliada) in casos.items():
            with self.subTest(nome):
                lista = [queimada(percentuais[0]), travada(1, percentuais[1])]
                resultado = self.rodar(cenario_lp(lista, total=2))
                self.assertEqual(self.cobertura(resultado)["caso"], "lista_completa")
                self.assertEqual(self.cobertura(resultado)["minimo_pct"], 99.0)
                if avaliada:
                    self.assert_avaliada(resultado)
                else:
                    self.assert_caminho_m4(resultado)

    def test_total_desconhecido_exige_soma_completa(self):
        totais = {
            "ausente": REMOVER,
            "nulo": None,
            "vazio": "",
            "texto": "muitos",
            "booleano verdadeiro": True,
            "booleano falso": False,
            "fracionario": 3509.5,
            "negativo": -3,
            "menor que n": 1,
            "lista": [3509],
        }
        for nome, total in totais.items():
            with self.subTest(nome):
                completa = self.rodar(cenario_lp([queimada("0.6"), travada(1, "0.4")], total=total))
                self.assertEqual(self.cobertura(completa)["caso"], "total_desconhecido")
                self.assertIsNone(self.cobertura(completa)["total_lp_holders"])
                self.assert_avaliada(completa)
                parcial = self.rodar(cenario_lp([queimada("0.6"), travada(1, "0.2")], total=total))
                self.assertEqual(self.cobertura(parcial)["caso"], "total_desconhecido")
                self.assert_caminho_m4(parcial)

    def test_teto_no_limite_exato_e_inclusivo(self):
        top_n_de_um = protocolo_com(lp_holders_top_n=1)
        no_limite = self.rodar_com_protocolo(cenario_lp([queimada("0.495")], total=2), top_n_de_um)
        self.assertAlmostEqual(self.cobertura(no_limite)["teto_pct"], 99.0, places=9)
        self.assert_avaliada(no_limite)
        abaixo = self.rodar_com_protocolo(cenario_lp([queimada("0.494")], total=2), top_n_de_um)
        self.assertAlmostEqual(self.cobertura(abaixo)["teto_pct"], 98.8, places=9)
        self.assert_caminho_m4(abaixo)

    def test_maximo_fora_no_limite_do_lp_destravado(self):
        top_n_de_um = protocolo_com(lp_holders_top_n=1)
        no_limite = self.rodar_com_protocolo(cenario_lp([queimada("0.5")], total=2), top_n_de_um)
        self.assertAlmostEqual(self.cobertura(no_limite)["maximo_fora_pct"], 50.0, places=9)
        self.assertIs(self.cobertura(no_limite)["maximo_fora_atinge_limite_destravado"], True)
        self.assertIs(self.cobertura(no_limite)["atinge_minimo"], True)
        self.assert_caminho_m4(no_limite)
        abaixo = self.rodar_com_protocolo(cenario_lp([queimada("0.500001")], total=2), top_n_de_um)
        self.assertIs(self.cobertura(abaixo)["maximo_fora_atinge_limite_destravado"], False)
        self.assert_avaliada(abaixo)

    def test_maximo_fora_pelo_que_falta_para_cem_usa_o_limite_do_protocolo(self):
        protocolo = protocolo_com(lp_destravado_max_pct=10, lp_holders_top_n=2)
        no_limite = self.rodar_com_protocolo(cenario_lp([queimada("0.6"), travada(1, "0.3")], total=5), protocolo)
        self.assertAlmostEqual(self.cobertura(no_limite)["maximo_fora_pct"], 10.0, places=9)
        self.assertEqual(self.cobertura(no_limite)["limite_destravado_pct"], 10.0)
        self.assert_caminho_m4(no_limite)
        abaixo = self.rodar_com_protocolo(cenario_lp([queimada("0.6"), travada(1, "0.305")], total=5), protocolo)
        self.assertAlmostEqual(self.cobertura(abaixo)["maximo_fora_pct"], 9.5, places=9)
        self.assert_avaliada(abaixo)

    def test_lista_inconsistente_com_v2_menor_par_ganha_o_rotulo(self):
        resultado = self.rodar(cenario_lp([destravada(1, POEIRA)], total=3509, v2_maior=False))
        self.assert_caminho_m4(resultado, v2_maior=False)
        self.assertIs(resultado["etapas"]["G3"]["brutos"]["lp_v2_sem_avaliacao"]["v2_maior_par"], False)
        self.assertIs(resultado["etapas"]["G3"]["brutos"]["lp_v2_sem_avaliacao"]["todas_posicoes_nft"], False)

    def test_entrada_listada_destravada_acima_do_limite_continua_vetando(self):
        casos = {
            "lista avaliada": ([destravada(1, "0.6"), queimada("0.395")], 2, True),
            "lista completa inconsistente": ([destravada(1, "0.6")], 1, False),
            "total desconhecido": ([destravada(1, "0.5"), queimada("0.1")], REMOVER, False),
        }
        for nome, (lista, total, avaliado) in casos.items():
            for v2_maior in (True, False):
                with self.subTest(nome, v2_maior=v2_maior):
                    resultado = self.rodar(cenario_lp(lista, total=total, v2_maior=v2_maior))
                    self.assertEqual(resultado["veredito"], gate.VEREDITO_VETO)
                    self.assertIn(gate.G_LP_DESTRAVADO, resultado["vetos"])
                    self.assertIs(self.cobertura(resultado)["avaliado"], avaliado)

    def test_percentual_invalido_torna_a_lista_desconhecida(self):
        casos = {
            "queimada sem percentual": [{"address": ENDERECO_QUEIMA, "is_locked": 0}, travada(1, "0.99")],
            "travada sem percentual": [queimada("0.99"), travada(1, None)],
            "travada acima de 100": [travada(1, "1.01")],
            "destravada negativa": [queimada("1"), destravada(2, "-0.01")],
        }
        for nome, lista in casos.items():
            with self.subTest(nome):
                resultado = self.rodar(cenario_lp(lista, total=2))
                cobertura = self.cobertura(resultado)
                self.assertEqual(cobertura["caso"], "percentual_invalido")
                self.assertIsNone(cobertura["cobertura_fungivel_pct"])
                self.assertIsNone(cobertura["cobertura_usada_pct"])
                self.assertEqual(cobertura["n_fungiveis_sem_percentual_valido"], 1)
                self.assert_caminho_m4(resultado)

    def test_destravada_sem_percentual_continua_no_ramo_de_campo_nulo(self):
        resultado = self.rodar(cenario_lp([destravada(1, None), queimada("0.99")], total=2))
        g3 = resultado["etapas"]["G3"]["brutos"]
        self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO)
        self.assertIn("lp_holders", g3["campos_nulos"])
        self.assertNotIn("lp_v2_cobertura_fungivel", g3)
        self.assertNotIn("lp_v2_sem_avaliacao", g3)

    def test_tolerancia_vem_do_protocolo(self):
        sem_tolerancia = protocolo_com(lp_lista_tolerancia_pct=0)
        lista_995 = [queimada("0.595"), travada(1, "0.4")]
        resultado = self.rodar_com_protocolo(cenario_lp(lista_995, total=2), sem_tolerancia)
        self.assertEqual(self.cobertura(resultado)["minimo_pct"], 100.0)
        self.assertEqual(self.cobertura(resultado)["tolerancia_pct"], 0.0)
        self.assert_caminho_m4(resultado)
        completa = self.rodar_com_protocolo(cenario_lp([queimada("0.6"), travada(1, "0.4")], total=2), sem_tolerancia)
        self.assert_avaliada(completa)
        tolerancia_maxima = protocolo_com(lp_lista_tolerancia_pct=10)
        self.assert_avaliada(self.rodar_com_protocolo(cenario_lp([queimada("0.5"), travada(1, "0.4")], total=2), tolerancia_maxima))
        self.assert_caminho_m4(self.rodar_com_protocolo(cenario_lp([queimada("0.5"), travada(1, "0.399")], total=2), tolerancia_maxima))

    def test_brutos_registram_a_contagem_usada(self):
        resultado = self.rodar(cenario_lp(lista_tipo_vin(), total=3509))
        cobertura = self.cobertura(resultado)
        self.assertEqual(cobertura["regra"], REGRAS_NOVAS["lp_v2_sem_avaliacao"])
        self.assertEqual(cobertura["regra_cobertura"], REGRAS_NOVAS["lp_cobertura_sem_nft"])
        self.assertEqual(cobertura["contagem"], "todas_as_fungiveis")
        self.assertEqual(cobertura["tolerancia_pct"], 1.0)
        self.assertEqual(cobertura["minimo_pct"], 99.0)
        self.assertEqual(cobertura["limite_destravado_pct"], 50.0)
        self.assertAlmostEqual(cobertura["cobertura_usada_pct"], cobertura["teto_pct"], places=9)
        self.assertIs(cobertura["atinge_minimo"], True)
        self.assertIs(cobertura["avaliado"], True)
        self.assertEqual(cobertura["efeito"], gate.EFEITO_LP_AVALIADO_PELOS_FUNGIVEIS)
        completa = self.cobertura(self.rodar(cenario_lp([queimada("0.6"), travada(1, "0.4")], total=2)))
        self.assertAlmostEqual(completa["cobertura_usada_pct"], 100.0, places=9)
        self.assertIsNone(completa["teto_pct"])
        self.assertIsNone(completa["maximo_fora_pct"])

    def test_sem_pool_v2_a_regra_nao_se_aplica(self):
        cenario = cenario_lp([destravada(1, POEIRA)], total=3509)
        cenario.pares_brutos = [par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, versao="v3")]
        resultado = self.rodar(cenario)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["vetos"] + resultado["nao_verificado"])
        self.assertNotIn("lp_v2_cobertura_fungivel", resultado["etapas"]["G3"]["brutos"])

    def test_fixture_limpa_do_repositorio_continua_aprovada_com_v2(self):
        cenario = Cenario()
        cenario.pares_brutos = [par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, versao="v2")]
        resultado = self.rodar(cenario)
        self.assert_avaliada(resultado)
        self.assertEqual(self.cobertura(resultado)["caso"], "lista_completa")

    def test_saida_sem_vocabulario_proibido(self):
        for lista, total in ((lista_tipo_vin(), 3509), ([destravada(1, POEIRA)], 3509)):
            with self.subTest(total=total, n=len(lista)):
                self.assert_sem_vocabulario_proibido(self.rodar(cenario_lp(lista, total=total), gate.MODO_INVESTIGAR))
        self.assertEqual(linguagem.ocorrencias_proibidas("\n".join([gate.MOTIVO_LP_V2_MAIOR_PAR, gate.MOTIVO_LP_V2_MENOR])), [])


class TesteProtocoloDaRodadaC(CasoGateC):
    def assert_recusado(self, protocolo: Dict[str, Any], trecho: str) -> None:
        with self.assertRaises(ValueError) as contexto:
            gate.validar_protocolo_do_gate(protocolo)
        self.assertIn(trecho, str(contexto.exception))
        with self.assertRaises(ValueError):
            gate.contexto_de_membro(Cenario().membro(), gate.MODO_DESCOBRIR, protocolo)
        contexto_gate = Cenario().contexto()
        contexto_gate["limiares"] = dict(protocolo.get("gate") or {})
        with self.assertRaises(ValueError):
            gate.executar_gate(self.cliente_de([]), contexto_gate, {"goplus": 1})

    def test_protocolo_atual_traz_os_valores_exatos(self):
        gate.validar_protocolo_do_gate(PROTOCOLO)
        for nome, valor in REGRAS_NOVAS.items():
            self.assertEqual(PROTOCOLO["gate"][nome], valor, nome)
            self.assertEqual(gate.REGRAS_DE_TEXTO_DO_GATE[nome], valor, nome)
        self.assertEqual(PROTOCOLO["gate"]["lp_lista_tolerancia_pct"], 1)
        self.assertIn("lp_lista_tolerancia_pct", gate.LIMIARES_OBRIGATORIOS)
        self.assertEqual(PROTOCOLO["provisorios"], [])

    def test_texto_divergente_e_recusado(self):
        for nome, valor in REGRAS_NOVAS.items():
            casos = [("ausente", REMOVER), ("nulo", None), ("outro valor", "sempre_nv"), ("maiusculas", valor.upper()), ("lista", [valor])]
            if nome in VALORES_DA_RODADA_ANTERIOR:
                casos.append(("valor da rodada anterior", VALORES_DA_RODADA_ANTERIOR[nome]))
            for descricao, conteudo in casos:
                with self.subTest(chave=nome, caso=descricao):
                    self.assert_recusado(protocolo_com(**{nome: conteudo}), nome)

    def test_tolerancia_fora_de_zero_a_dez_e_recusada(self):
        for descricao, conteudo in (("ausente", REMOVER), ("nulo", None), ("texto", "abc"), ("booleano", True), ("infinito", float("inf")), ("nan", float("nan"))):
            with self.subTest(descricao):
                self.assert_recusado(protocolo_com(lp_lista_tolerancia_pct=conteudo), "lp_lista_tolerancia_pct")
        for descricao, conteudo in (("negativa", -0.1), ("acima de dez", 10.5), ("onze", 11), ("cem", 100)):
            with self.subTest(descricao):
                self.assert_recusado(protocolo_com(lp_lista_tolerancia_pct=conteudo), "[0, 10]")
        for conteudo in (0, 10, 1, "1", 2.5):
            with self.subTest(conteudo=conteudo):
                gate.validar_protocolo_do_gate(protocolo_com(lp_lista_tolerancia_pct=conteudo))

    def test_protocolo_em_disco_tem_as_chaves_na_secao_gate(self):
        bruto = json.loads(json.dumps(PROTOCOLO))
        secao = bruto["gate"]
        for nome in list(REGRAS_NOVAS) + ["lp_lista_tolerancia_pct"]:
            self.assertIn(nome, secao)
        copia = copy.deepcopy(PROTOCOLO)
        copia["gate"]["lp_lista_tolerancia_pct"] = 1.0
        gate.validar_protocolo_do_gate(copia)
