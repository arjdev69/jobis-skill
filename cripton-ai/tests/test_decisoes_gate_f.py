from __future__ import annotations

import contextlib
import http.client
import io
import json
import socket
import urllib.request
import urllib.response
from datetime import date
from typing import Any, Dict, List, Optional, Tuple
from unittest import mock

from apoio import CasoComDados, resposta_fixture
from test_decisoes_gate import REMOVER, lp_so_nft, protocolo_com
from test_decisoes_gate_c import cenario_lp, cenario_sem, destravada, queimada, sourcify_nao_verificado, travada, url_goplus, url_honeypot, url_sourcify
from test_decisoes_gate_d import ASSET_KEY_SNAPSHOT, CasoGateD
from test_decisoes_integracao import ClienteProibido, protocolo_alterado
from test_decisoes_reavaliacao import APROVADO, BaseReavaliacao, CenarioReavaliacao
from test_descobrir import BaseDescoberta, CenarioFalso, tokens_padrao, url_token_pairs
from test_gate import PROTOCOLO, Cenario

import cenarios
import comum
import descobrir
import desfechos
import ficha
import gate
import http_util
import linguagem
import mercado
import onchain
import reconfirmar
import snapshot
import universo

NV_HOST_NAO_PERMITIDO = "NV_HOST_NAO_PERMITIDO"
REGRA_COM_NFT_NOVA = "so_queimadas_ou_travadas_e_soma_ate_100_mais_tolerancia"
REGRA_COM_NFT_ANTERIOR = "so_queimadas_ou_travadas"
MOTIVO_SOMA_ACIMA_COM_NFT = "com posição NFT, a lista é inconsistente: a soma das entradas fungíveis passa de 100 mais lp_lista_tolerancia_pct"
REGRAS_DE_TEXTO_SEM_MUDANCA = {
    "cannot_sell_all_ausente": "nv_sem_simulacao_ok",
    "lp_v2_sem_avaliacao": "nv_se_v2_maior_par_e_lp_nao_avaliado",
    "lp_cobertura_sem_nft": "consistencia_top_n_lista_cheia_e_soma_ate_100_mais_tolerancia",
    "liq_inflada_conjunto": "soma_das_fracoes_contra_fracao_material",
    "honeypot_so_heuristica": "nv_com_simulacao_ok_e_taxas_no_limite",
    "reavaliacao_nv_rede": "uma_vez_no_fim_do_gate_e_na_retomada_sem_host_parado",
    "nv_reavaliaveis": "rede_sem_allowlist_derivados_de_rede_e_goplus_code_2_ou_5000",
    "protocolo_morto": "deprecated_ou_deadfrom_em_todos_rugged_em_qualquer",
}
HOST_FORA = "desvio.invalid"
DESTINO_FORA = "https://desvio.invalid/caminho?token=valor-sintetico"
DETALHE_DO_DESVIO = "redirecionamento para host fora da allowlist deste comando: desvio.invalid"
TIPO_DESVIO = "RedirecionamentoForaDaAllowlist"
URL_ORIGEM = gate.url_goplus("ethereum", "0x" + "ab" * 20)
URL_RPC = comum.REDES["ethereum"]["rpcs"][0]
CHAMADAS_SEM_FALHA = {"goplus": 1, "honeypot": 1, "sourcify": 1, "rpc": 4}
TEXTO_DA_ORIENTACAO = "corrija a allowlist, colete um snapshot novo e abra outra ficha"


def posicao_nft(indice: int = 0) -> Dict[str, Any]:
    return {"address": "0x" + "c" * 38 + f"{indice:02x}", "is_contract": 1, "percent": "0", "is_locked": 0, "NFT_list": [{"NFT_id": str(7 + indice), "amount": "1"}]}


def desvio(status: int, url: str, host: str = HOST_FORA) -> Exception:
    return http_util.RedirecionamentoForaDaAllowlist(status, url, host)


def erro_http_do_desvio(status: int) -> Dict[str, Any]:
    return {"tipo": TIPO_DESVIO, "status": status, "detalhe": DETALHE_DO_DESVIO, "host_destino": HOST_FORA}


def resposta_http(url: str, codigo: int, corpo: bytes, cabecalhos: Dict[str, str]) -> urllib.response.addinfourl:
    mensagem = http.client.HTTPMessage()
    for nome, conteudo in cabecalhos.items():
        mensagem[nome] = conteudo
    resposta = urllib.response.addinfourl(io.BytesIO(corpo), mensagem, url, codigo)
    resposta.msg = http.client.responses.get(codigo, "sintetico")
    return resposta


class RedeFalsa(urllib.request.BaseHandler):
    handler_order = 50

    def __init__(self, respostas: List[Dict[str, Any]], desvios: Dict[str, Tuple[int, str]], status_por_url: Dict[str, int]):
        self.respostas = {(entrada.get("metodo", "GET").upper(), entrada["url"], comum.json_canonico(entrada.get("corpo"))): entrada for entrada in respostas}
        self.desvios = dict(desvios)
        self.status_por_url = dict(status_por_url)
        self.pedidos: List[str] = []
        self.inesperados: List[str] = []

    def https_open(self, pedido: urllib.request.Request) -> urllib.response.addinfourl:
        url = pedido.full_url
        self.pedidos.append(url)
        if url in self.desvios:
            codigo, destino = self.desvios[url]
            return resposta_http(url, codigo, b"", {"Location": destino, "Content-Length": "0"})
        if url in self.status_por_url:
            return resposta_http(url, self.status_por_url[url], b'{"message": "indisponivel"}', {"Content-Type": "application/json"})
        corpo = json.loads(pedido.data.decode("utf-8")) if pedido.data else None
        chave = (pedido.get_method().upper(), url, comum.json_canonico(corpo))
        if chave not in self.respostas:
            self.inesperados.append(url)
            raise AssertionError(f"pedido sem resposta na rede falsa: {url}")
        entrada = self.respostas[chave]
        corpo_resposta = json.dumps(entrada.get("dados")).encode("utf-8")
        return resposta_http(url, int(entrada.get("status", 200)), corpo_resposta, {"Content-Type": "application/json"})

    def http_open(self, pedido: urllib.request.Request) -> urllib.response.addinfourl:
        self.inesperados.append(pedido.full_url)
        raise AssertionError(f"pedido http fora do esperado: {pedido.full_url}")


def cliente_com_rede_falsa(
    respostas: List[Dict[str, Any]],
    desvios: Optional[Dict[str, Tuple[int, str]]] = None,
    status_por_url: Optional[Dict[str, int]] = None,
    hosts_permitidos: Optional[frozenset] = None,
) -> Tuple[http_util.Cliente, RedeFalsa]:
    cliente = http_util.Cliente(hosts_permitidos=hosts_permitidos, usar_cache=False, guardar_bruto=False, dormir=lambda _segundos: None)
    rede = RedeFalsa(respostas, desvios or {}, status_por_url or {})
    cliente._opener.add_handler(rede)
    return cliente, rede


def bloquear_rede(*_argumentos: Any, **_opcoes: Any) -> Any:
    raise AssertionError("rede real bloqueada no teste")


class SemRedeReal:
    def setUp(self) -> None:
        super().setUp()
        remendo = mock.patch.object(socket, "create_connection", bloquear_rede)
        remendo.start()
        self.addCleanup(remendo.stop)


class CasoGateF(SemRedeReal, CasoGateD):
    def motivo_esperado(self, *razoes: str, par: str = gate.MOTIVO_LP_V2_MAIOR_PAR) -> str:
        return f"{gate.MOTIVO_LP_NAO_AVALIADO} ({'; '.join(razoes)}); {par}"

    def rodar_na_rede_falsa(
        self,
        cenario: Cenario,
        desvios: Optional[Dict[str, Tuple[int, str]]] = None,
        status_por_url: Optional[Dict[str, int]] = None,
        modo: str = gate.MODO_DESCOBRIR,
        orcamento: Optional[Dict[str, Any]] = None,
        hosts_permitidos: frozenset = http_util.HOSTS_DESCOBERTA,
    ) -> Dict[str, Any]:
        cliente, rede = cliente_com_rede_falsa(cenario.respostas(), desvios, status_por_url, hosts_permitidos)
        self.rede = rede
        resultado = self.rodar(cenario, modo, orcamento={"goplus": 25} if orcamento is None else orcamento, cliente=cliente)
        self.assertEqual(rede.inesperados, [])
        self.assertFalse(any(HOST_FORA in pedido for pedido in rede.pedidos), rede.pedidos)
        return resultado


class TesteM4gTetoDaSomaComNft(CasoGateF):
    def caso_da_rodada_7(self) -> List[Dict[str, Any]]:
        return [posicao_nft(), queimada("0.8"), travada(1, "0.7")]

    def test_caso_da_rodada_7_com_v2_maior_par_vai_para_nv_goplus_campos_nulos(self):
        for total in (REMOVER, 3, 50):
            with self.subTest(total=total):
                resultado = self.rodar(cenario_lp(self.caso_da_rodada_7(), total=total))
                cobertura = self.cobertura(resultado)
                self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 150.0, places=9)
                self.assertAlmostEqual(cobertura["cobertura_usada_pct"], 150.0, places=9)
                self.assertIs(cobertura["atinge_minimo"], True)
                self.assertEqual(cobertura["maximo_pct"], 101.0)
                self.assertIs(cobertura["soma_acima_do_maximo"], True)
                self.assertEqual(cobertura["regra_cobertura"], REGRA_COM_NFT_NOVA)
                self.assertEqual(cobertura["contagem"], REGRA_COM_NFT_ANTERIOR)
                self.assert_caminho_m4(resultado, True)
                self.assertEqual(resultado["nao_verificado"], [gate.NV_GOPLUS_CAMPOS_NULOS])
                self.assertEqual(resultado["etapas"]["G3"]["brutos"]["campos_nulos"], ["lp_holders"])
                self.assertEqual(self.motivo(resultado), self.motivo_esperado(MOTIVO_SOMA_ACIMA_COM_NFT))

    def test_caso_da_rodada_7_com_v2_menor_par_so_ganha_o_rotulo(self):
        resultado = self.rodar(cenario_lp(self.caso_da_rodada_7(), v2_maior=False))
        self.assert_caminho_m4(resultado, False)
        self.assertIs(self.cobertura(resultado)["soma_acima_do_maximo"], True)
        self.assertIs(resultado["etapas"]["G3"]["brutos"]["lp_v2_sem_avaliacao"]["v2_maior_par"], False)
        self.assertEqual(self.motivo(resultado), self.motivo_esperado(MOTIVO_SOMA_ACIMA_COM_NFT, par=gate.MOTIVO_LP_V2_MENOR))

    def test_soma_de_101_e_aceita_e_101_01_vai_para_o_m4(self):
        aceita = self.rodar(cenario_lp([posicao_nft(), queimada("0.6"), travada(1, "0.41")]))
        cobertura = self.cobertura(aceita)
        self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 101.0, places=9)
        self.assertEqual(cobertura["maximo_pct"], 101.0)
        self.assertIs(cobertura["soma_acima_do_maximo"], False)
        self.assert_avaliada(aceita)
        com_ruido = self.rodar(cenario_lp([posicao_nft()] + [travada(indice, "0.101") for indice in range(10)]))
        cobertura = self.cobertura(com_ruido)
        self.assertGreater(cobertura["cobertura_fungivel_pct"], cobertura["maximo_pct"])
        self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 101.0, places=9)
        self.assertIs(cobertura["soma_acima_do_maximo"], False)
        self.assert_avaliada(com_ruido)
        for v2_maior in (True, False):
            with self.subTest(v2_maior=v2_maior):
                acima = self.rodar(cenario_lp([posicao_nft(), queimada("0.6"), travada(1, "0.4101")], v2_maior=v2_maior))
                cobertura = self.cobertura(acima)
                self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 101.01, places=9)
                self.assertIs(cobertura["atinge_minimo"], True)
                self.assertIs(cobertura["soma_acima_do_maximo"], True)
                self.assert_caminho_m4(acima, v2_maior)

    def test_soma_alta_com_entradas_destravadas_tambem_e_inconsistente(self):
        com_destravada = self.rodar(cenario_lp([posicao_nft(), queimada("0.6"), destravada(1, "0.45")]))
        cobertura = self.cobertura(com_destravada)
        self.assertAlmostEqual(cobertura["cobertura_usada_pct"], 60.0, places=9)
        self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 105.0, places=9)
        self.assertIs(cobertura["atinge_minimo"], True)
        self.assertIs(cobertura["soma_acima_do_maximo"], True)
        self.assertNotIn(gate.G_LP_DESTRAVADO, com_destravada["vetos"])
        self.assert_caminho_m4(com_destravada)
        self.assertEqual(self.motivo(com_destravada), self.motivo_esperado(MOTIVO_SOMA_ACIMA_COM_NFT))
        so_destravadas = self.rodar(cenario_lp([posicao_nft(), destravada(1, "0.4"), destravada(2, "0.4"), destravada(3, "0.3")]))
        cobertura = self.cobertura(so_destravadas)
        self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 110.0, places=9)
        self.assertEqual(cobertura["cobertura_usada_pct"], 0.0)
        self.assertIs(cobertura["atinge_minimo"], False)
        self.assertIs(cobertura["soma_acima_do_maximo"], True)
        self.assert_caminho_m4(so_destravadas)
        self.assertEqual(self.motivo(so_destravadas), self.motivo_esperado(MOTIVO_SOMA_ACIMA_COM_NFT, gate.MOTIVO_LP_COM_NFT_ABAIXO_DO_MINIMO))

    def test_lista_so_nft_e_fungivel_sem_percentual_valido_seguem_como_antes(self):
        so_nft = self.rodar(cenario_lp(lp_so_nft()))
        cobertura = self.cobertura(so_nft)
        self.assertEqual(cobertura["n_fungiveis"], 0)
        self.assertEqual(cobertura["cobertura_fungivel_pct"], 0.0)
        self.assertIs(cobertura["soma_acima_do_maximo"], False)
        self.assertIs(cobertura["avaliado"], False)
        self.assert_caminho_m4(so_nft)
        self.assertEqual(self.motivo(so_nft), self.motivo_esperado(gate.MOTIVO_LP_COM_NFT_ABAIXO_DO_MINIMO))
        invalidas = {
            "queimada sem percentual": {"address": "0x000000000000000000000000000000000000dead", "is_locked": 0},
            "travada acima de 100": travada(1, "1.5"),
            "destravada negativa": destravada(2, "-0.01"),
        }
        for nome, entrada in invalidas.items():
            with self.subTest(nome):
                resultado = self.rodar(cenario_lp([posicao_nft(), queimada("0.9"), travada(3, "0.9"), entrada]))
                cobertura = self.cobertura(resultado)
                self.assertIsNone(cobertura["cobertura_fungivel_pct"])
                self.assertIsNone(cobertura["cobertura_usada_pct"])
                self.assertIsNone(cobertura["soma_acima_do_maximo"])
                self.assertEqual(cobertura["maximo_pct"], 101.0)
                self.assert_caminho_m4(resultado)
                self.assertEqual(self.motivo(resultado), self.motivo_esperado(gate.MOTIVO_LP_COM_NFT_PERCENTUAL_INVALIDO))

    def test_maximo_usa_a_tolerancia_do_protocolo(self):
        sem_tolerancia = protocolo_com(lp_lista_tolerancia_pct=0)
        aceita = self.rodar_com_protocolo(cenario_lp([posicao_nft(), queimada("0.6"), travada(1, "0.4")]), sem_tolerancia)
        self.assertEqual(self.cobertura(aceita)["maximo_pct"], 100.0)
        self.assert_avaliada(aceita)
        acima = self.rodar_com_protocolo(cenario_lp([posicao_nft(), queimada("0.6"), travada(1, "0.4001")]), sem_tolerancia)
        self.assertIs(self.cobertura(acima)["soma_acima_do_maximo"], True)
        self.assert_caminho_m4(acima)
        tolerancia_maxima = protocolo_com(lp_lista_tolerancia_pct=10)
        self.assert_avaliada(self.rodar_com_protocolo(cenario_lp([posicao_nft(), queimada("0.6"), travada(1, "0.5")]), tolerancia_maxima))
        self.assert_caminho_m4(self.rodar_com_protocolo(cenario_lp([posicao_nft(), queimada("0.6"), travada(1, "0.5001")]), tolerancia_maxima))

    def test_motivo_novo_gravado_e_textos_sem_vocabulario_proibido(self):
        self.assertEqual(gate.MOTIVO_LP_COM_NFT_SOMA_ACIMA, MOTIVO_SOMA_ACIMA_COM_NFT)
        self.assertEqual(linguagem.ocorrencias_proibidas("\n".join([MOTIVO_SOMA_ACIMA_COM_NFT, REGRA_COM_NFT_NOVA])), [])
        resultado = self.rodar(cenario_lp(self.caso_da_rodada_7()), gate.MODO_INVESTIGAR)
        self.assertIn(MOTIVO_SOMA_ACIMA_COM_NFT, self.motivo(resultado))
        self.assert_sem_vocabulario_proibido(resultado)


class TesteProtocoloDaM4g(CasoGateF):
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
        with self.assertRaises(descobrir.ErroDescoberta) as partida:
            descobrir.conferir_configuracao_da_descoberta(protocolo)
        self.assertEqual(partida.exception.codigo, 2)
        self.assertIn(trecho, str(partida.exception))

    def test_protocolo_traz_a_regra_nova_e_separa_a_contagem(self):
        gate.validar_protocolo_do_gate(PROTOCOLO)
        self.assertEqual(PROTOCOLO["gate"]["lp_cobertura_com_nft"], REGRA_COM_NFT_NOVA)
        self.assertEqual(gate.REGRAS_DE_TEXTO_DO_GATE["lp_cobertura_com_nft"], REGRA_COM_NFT_NOVA)
        self.assertEqual(gate.REGRA_LP_COM_NFT, REGRA_COM_NFT_NOVA)
        self.assertEqual(gate.CONTAGEM_SO_QUEIMADAS_OU_TRAVADAS, REGRA_COM_NFT_ANTERIOR)
        self.assertEqual({nome: valor for nome, valor in gate.REGRAS_DE_TEXTO_DO_GATE.items() if nome != "lp_cobertura_com_nft"}, REGRAS_DE_TEXTO_SEM_MUDANCA)
        for nome, valor in REGRAS_DE_TEXTO_SEM_MUDANCA.items():
            self.assertEqual(PROTOCOLO["gate"][nome], valor, nome)
        self.assertEqual(PROTOCOLO["provisorios"], [])

    def test_valor_antigo_e_recusado_com_codigo_2(self):
        self.assert_recusado(protocolo_com(lp_cobertura_com_nft=REGRA_COM_NFT_ANTERIOR), "lp_cobertura_com_nft")
        self.assert_recusado(protocolo_com(lp_cobertura_com_nft=REMOVER), "lp_cobertura_com_nft")

    def test_snapshot_recusa_o_valor_antigo_antes_da_rede(self):
        protocolo, _sha = protocolo_alterado("gate", "lp_cobertura_com_nft", REGRA_COM_NFT_ANTERIOR)
        with self.assertRaises(snapshot.ErroColeta) as contexto:
            snapshot.coletar(ClienteProibido(), ASSET_KEY_SNAPSHOT, protocolo=protocolo)
        self.assertEqual(contexto.exception.codigo, 2)
        self.assertIn("lp_cobertura_com_nft", str(contexto.exception))
        self.assertFalse((self.dados / "fichas").exists())


class TesteG3hRedirecionamentoNoCliente(SemRedeReal, CasoComDados):
    def assert_contou_como_resposta(self, cliente: http_util.Cliente, host: str = "api.gopluslabs.io") -> None:
        registro = cliente.estatisticas()[host]
        self.assertEqual((registro["chamadas"], registro["erros"]), (1, 1))

    def test_excecao_nova_e_falha_de_allowlist_e_erro_http(self):
        self.assertTrue(issubclass(http_util.RedirecionamentoForaDaAllowlist, http_util.HostNaoPermitido))
        self.assertTrue(issubclass(http_util.RedirecionamentoForaDaAllowlist, http_util.ErroHttp))

    def test_desvio_para_host_fora_da_allowlist_levanta_a_excecao_nova(self):
        for codigo in (301, 302, 303, 307):
            with self.subTest(codigo=codigo):
                cliente, rede = cliente_com_rede_falsa([], {URL_ORIGEM: (codigo, DESTINO_FORA)})
                with self.assertRaises(http_util.RedirecionamentoForaDaAllowlist) as contexto:
                    cliente.get_json(URL_ORIGEM)
                erro = contexto.exception
                self.assertIsInstance(erro, http_util.HostNaoPermitido)
                self.assertIsInstance(erro, http_util.ErroHttp)
                self.assertEqual(erro.status, codigo)
                self.assertEqual(erro.url, URL_ORIGEM)
                self.assertEqual(erro.host_destino, HOST_FORA)
                self.assertEqual(erro.detalhe, DETALHE_DO_DESVIO)
                self.assertNotIn("?", erro.detalhe)
                self.assertNotIn("valor-sintetico", str(erro))
                self.assertNotIn("/caminho", str(erro))
                self.assertEqual(rede.pedidos, [URL_ORIGEM])
                self.assertEqual(rede.inesperados, [])
                self.assert_contou_como_resposta(cliente)

    def test_desvio_para_fora_vale_para_qualquer_esquema_e_para_a_allowlist_do_comando(self):
        casos = {
            "http fora": ("http://desvio.invalid/x?y=1", None, HOST_FORA),
            "ftp fora": ("ftp://desvio.invalid/x", None, HOST_FORA),
            "maiúsculas": ("HTTPS://DESVIO.INVALID/x", None, HOST_FORA),
            "com credencial": ("https://usuario@desvio.invalid/x", None, HOST_FORA),
            "host conhecido fora do comando": ("https://api.honeypot.is/v2/IsHoneypot?address=0x1", http_util.HOSTS_DESCOBERTA - {"api.honeypot.is"}, "api.honeypot.is"),
            "câmbio fora da descoberta": ("https://api.frankfurter.dev/v1/2026-12-01", http_util.HOSTS_DESCOBERTA, "api.frankfurter.dev"),
        }
        for nome, (destino, permitidos, host) in casos.items():
            with self.subTest(nome):
                cliente, rede = cliente_com_rede_falsa([], {URL_ORIGEM: (302, destino)}, hosts_permitidos=permitidos)
                with self.assertRaises(http_util.RedirecionamentoForaDaAllowlist) as contexto:
                    cliente.get_json(URL_ORIGEM)
                self.assertEqual(contexto.exception.host_destino, host)
                self.assertEqual(contexto.exception.status, 302)
                self.assertEqual(rede.pedidos, [URL_ORIGEM])
        cliente, rede = cliente_com_rede_falsa([], {URL_RPC: (307, DESTINO_FORA)})
        with self.assertRaises(http_util.RedirecionamentoForaDaAllowlist) as contexto:
            cliente.post_json(URL_RPC, onchain.corpo_rpc("eth_blockNumber", []))
        self.assertEqual(contexto.exception.status, 307)
        self.assertEqual(contexto.exception.url, URL_RPC)
        self.assertEqual(rede.pedidos, [URL_RPC])

    def test_outro_host_permitido_http_no_mesmo_host_ou_destino_sem_host_continuam_erro_http_simples(self):
        destinos = {
            "outro host permitido": "https://api.honeypot.is/v2/IsHoneypot?address=0x1",
            "http no mesmo host": URL_ORIGEM.replace("https://", "http://"),
            "destino sem host": "ftp:///sem-host",
            "outra porta no mesmo host": "https://api.gopluslabs.io:8443/x",
        }
        for nome, destino in destinos.items():
            with self.subTest(nome):
                cliente, rede = cliente_com_rede_falsa([], {URL_ORIGEM: (302, destino)})
                with self.assertRaises(http_util.ErroHttp) as contexto:
                    cliente.get_json(URL_ORIGEM)
                self.assertIs(type(contexto.exception), http_util.ErroHttp)
                self.assertNotIsInstance(contexto.exception, http_util.HostNaoPermitido)
                self.assertEqual(contexto.exception.status, 302)
                self.assertEqual(rede.pedidos, [URL_ORIGEM])
                self.assert_contou_como_resposta(cliente)

    def test_mesmo_host_com_https_continua_seguido(self):
        destino = "https://api.gopluslabs.io/api/v1/token_security/1?contract_addresses=0x" + "cd" * 20
        dados = {"code": 1, "message": "OK", "result": {}}
        cliente, rede = cliente_com_rede_falsa([resposta_fixture(destino, dados)], {URL_ORIGEM: (302, destino)})
        resposta = cliente.get_json(URL_ORIGEM)
        self.assertEqual(resposta.status, 200)
        self.assertEqual(resposta.dados, dados)
        self.assertEqual(rede.pedidos, [URL_ORIGEM, destino])
        self.assertEqual(rede.inesperados, [])


class TesteG3hRedirecionamentoNoGate(CasoGateF):
    def test_rede_falsa_sem_desvio_aprova_como_as_fixtures(self):
        resultado = self.rodar_na_rede_falsa(Cenario())
        self.assertEqual(resultado["veredito"], gate.VEREDITO_APROVADO, resultado["nao_verificado"])
        self.assertEqual(resultado["chamadas"], CHAMADAS_SEM_FALHA)

    def test_goplus_desviado_para_fora_vira_nv_host_nao_permitido_e_conta_a_chamada(self):
        for modo in gate.MODOS:
            with self.subTest(modo=modo):
                cenario = Cenario()
                orcamento = {"goplus": 25}
                resultado = self.rodar_na_rede_falsa(cenario, {url_goplus(cenario): (302, DESTINO_FORA)}, modo=modo, orcamento=orcamento)
                self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO)
                self.assertEqual(resultado["nao_verificado"], [NV_HOST_NAO_PERMITIDO])
                self.assertEqual(resultado["etapas"]["G3"]["nao_verificado"], [NV_HOST_NAO_PERMITIDO])
                self.assertEqual(resultado["nv_transitorios"], {})
                self.assertEqual(resultado["chamadas"], CHAMADAS_SEM_FALHA)
                self.assertEqual(orcamento["goplus"], 24)
                brutos = resultado["etapas"]["G3"]["brutos"]
                self.assertEqual(brutos["orcamento_goplus_antes"], 25)
                self.assertEqual(brutos["erro"], gate.ERRO_HOST_FORA_DA_ALLOWLIST)
                self.assertEqual(brutos["erro_http"], erro_http_do_desvio(302))
                self.assertNotIn("valor-sintetico", json.dumps(resultado))
                self.assertIs(descobrir.nv_reavaliavel(resultado), False)
                self.assertIs(descobrir.tem_falha_de_rede(resultado), False)

    def test_goplus_desviado_para_fora_nao_deriva_nv_sourcify(self):
        cenario = Cenario()
        sourcify_nao_verificado(cenario, "404")
        resultado = self.rodar_na_rede_falsa(cenario, {url_goplus(cenario): (302, DESTINO_FORA)})
        self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_SOURCIFY, NV_HOST_NAO_PERMITIDO]))
        self.assertEqual(resultado["nv_transitorios"], {})
        self.assertIs(descobrir.nv_reavaliavel(resultado), False)
        com_erro_http = self.rodar_na_rede_falsa(cenario, status_por_url={url_goplus(cenario): 503})
        self.assertEqual(com_erro_http["nv_transitorios"], {gate.NV_SOURCIFY: gate.ORIGEM_GOPLUS_SEM_RESPOSTA})

    def test_goplus_desviado_para_host_permitido_continua_erro_de_rede(self):
        cenario = Cenario()
        orcamento = {"goplus": 25}
        resultado = self.rodar_na_rede_falsa(cenario, {url_goplus(cenario): (302, "https://api.honeypot.is/v2/x")}, orcamento=orcamento)
        self.assertEqual(resultado["nao_verificado"], [gate.NV_ERRO_REDE])
        erro_http = resultado["etapas"]["G3"]["brutos"]["erro_http"]
        self.assertEqual((erro_http["tipo"], erro_http["status"]), ("ErroHttp", 302))
        self.assertEqual(orcamento["goplus"], 24)
        self.assertEqual(resultado["chamadas"]["goplus"], 1)
        self.assertIs(descobrir.nv_reavaliavel(resultado), True)

    def test_honeypot_desviado_para_fora_vira_nv_host_nao_permitido_sem_derivado(self):
        for modo in gate.MODOS:
            with self.subTest(modo=modo):
                cenario = cenario_sem("cannot_sell_all")
                orcamento = {"goplus": 25}
                resultado = self.rodar_na_rede_falsa(cenario, {url_honeypot(cenario): (302, DESTINO_FORA)}, modo=modo, orcamento=orcamento)
                self.assertEqual(sorted(resultado["nao_verificado"]), sorted([NV_HOST_NAO_PERMITIDO, gate.NV_GOPLUS_CAMPOS_NULOS]))
                g4 = resultado["etapas"]["G4"]
                self.assertEqual(g4["nao_verificado"], [NV_HOST_NAO_PERMITIDO])
                self.assertEqual(g4["brutos"]["erro"], gate.ERRO_HOST_FORA_DA_ALLOWLIST)
                self.assertEqual(g4["brutos"]["erro_http"], erro_http_do_desvio(302))
                self.assertEqual(resultado["nv_transitorios"], {})
                self.assertEqual(resultado["chamadas"], CHAMADAS_SEM_FALHA)
                self.assertEqual(orcamento["goplus"], 24)
                self.assertIs(descobrir.nv_reavaliavel(resultado), False)

    def test_todas_as_rpcs_desviadas_para_fora_dao_nv_host_nao_permitido(self):
        for nome_rede in ("ethereum", "bsc"):
            with self.subTest(rede=nome_rede):
                cenario = Cenario(rede=nome_rede)
                rpcs = comum.REDES[nome_rede]["rpcs"]
                resultado = self.rodar_na_rede_falsa(cenario, {url: (307, DESTINO_FORA) for url in rpcs})
                g0 = resultado["etapas"]["G0"]
                self.assertEqual(g0["nao_verificado"], [NV_HOST_NAO_PERMITIDO])
                self.assertIn(NV_HOST_NAO_PERMITIDO, resultado["nao_verificado"])
                self.assertNotIn(gate.NV_ERRO_REDE, resultado["nao_verificado"])
                self.assertEqual(resultado["nv_transitorios"], {})
                self.assertEqual(resultado["chamadas"]["rpc"], len(rpcs))
                self.assertEqual([falha["erro"] for falha in g0["brutos"]["erro_rpc"]], [TIPO_DESVIO] * len(rpcs))
                self.assertEqual([falha["erro_http"] for falha in g0["brutos"]["erro_rpc"]], [erro_http_do_desvio(307)] * len(rpcs))
                self.assertIs(descobrir.nv_reavaliavel(resultado), False)
                self.assertIs(descobrir.tem_falha_de_rede(resultado), False)

    def test_rpc_desviada_junto_de_falha_de_rede_continua_nv_erro_rede(self):
        cenario = Cenario(rede="bsc")
        rpcs = comum.REDES["bsc"]["rpcs"]
        self.assertGreaterEqual(len(rpcs), 2)
        resultado = self.rodar_na_rede_falsa(cenario, {rpcs[0]: (302, DESTINO_FORA)}, {url: 503 for url in rpcs[1:]})
        self.assertEqual(resultado["etapas"]["G0"]["nao_verificado"], [gate.NV_ERRO_REDE])
        self.assertIs(descobrir.nv_reavaliavel(resultado), True)

    def test_recusa_direta_continua_sem_contar_e_sem_descontar(self):
        cenario = Cenario()
        orcamento = {"goplus": 25}
        resultado = self.rodar_na_rede_falsa(cenario, orcamento=orcamento, hosts_permitidos=http_util.HOSTS_DESCOBERTA - {"api.gopluslabs.io"})
        self.assertEqual(resultado["nao_verificado"], [NV_HOST_NAO_PERMITIDO])
        self.assertEqual(resultado["chamadas"], dict(CHAMADAS_SEM_FALHA, goplus=0))
        self.assertEqual(orcamento["goplus"], 25)
        self.assertEqual(resultado["etapas"]["G3"]["brutos"]["erro_http"], {"tipo": "HostNaoPermitido", "status": None, "detalhe": None})
        self.assertNotIn(url_goplus(cenario), self.rede.pedidos)
        self.assertIs(descobrir.nv_reavaliavel(resultado), False)

    def test_sourcify_desviado_para_fora_nao_e_falha_de_rede(self):
        cenario = Cenario()
        desviado = self.rodar_na_rede_falsa(cenario, {url_sourcify(cenario): (302, DESTINO_FORA)}, {url_goplus(cenario): 503})
        g5 = desviado["etapas"]["G5"]
        self.assertEqual(g5["nao_verificado"], [gate.NV_SOURCIFY])
        self.assertEqual(g5["brutos"]["erro_http"], erro_http_do_desvio(302))
        self.assertEqual(sorted(desviado["nao_verificado"]), sorted([gate.NV_ERRO_REDE, gate.NV_SOURCIFY]))
        self.assertEqual(desviado["nv_transitorios"], {})
        self.assertEqual(desviado["chamadas"]["sourcify"], 1)
        self.assertIs(descobrir.nv_reavaliavel(desviado), False)
        com_erro_http = self.rodar_na_rede_falsa(cenario, status_por_url={url_sourcify(cenario): 503, url_goplus(cenario): 503})
        self.assertEqual(com_erro_http["nv_transitorios"], {gate.NV_SOURCIFY: gate.ORIGEM_SOURCIFY_SEM_RESPOSTA_POR_REDE})
        self.assertIs(descobrir.nv_reavaliavel(com_erro_http), True)


class TesteG3hNoEstagioGateDoDescobrir(BaseReavaliacao):
    def test_token_pairs_desviado_para_fora_nao_e_falha_de_rede_nem_reavaliado(self):
        url = url_token_pairs("arbitrum", "0x" + "00" * 20)
        cenario = CenarioReavaliacao({}, {0: [desvio(302, url), None]})
        alfa = cenario.chave(0)
        self.rodar_ok(cenario, "tudo")
        run_id = self.ultima_run()
        gate_ck = self.gate_ck(run_id)
        resultado = gate_ck["resultados"][alfa]
        self.assertEqual(resultado["nao_verificado"], [descobrir.NV_LIQUIDEZ])
        self.assertNotIn("falha_de_rede_token_pairs", resultado)
        self.assertNotIn("tentativa_anterior", resultado)
        self.assertEqual(resultado["erro_http"]["tipo"], TIPO_DESVIO)
        self.assertEqual(resultado["erro_http"]["status"], 302)
        self.assertEqual(resultado["erro_http"]["host_destino"], HOST_FORA)
        self.assertIn(TIPO_DESVIO, resultado["erro"])
        self.assertIs(descobrir.nv_reavaliavel(resultado), False)
        self.assertIs(descobrir.tem_falha_de_rede(resultado), False)
        self.assertEqual(gate_ck["reavaliados"], [])
        self.assertEqual(gate_ck["nao_reavaliados"], {})
        self.assertEqual(cenario.chamadas["pares:" + alfa], 1)
        self.assert_verificacao_ok(run_id)

    def test_token_pairs_com_erro_http_302_continua_reavaliado(self):
        url = url_token_pairs("arbitrum", "0x" + "00" * 20)
        cenario = CenarioReavaliacao({}, {0: [http_util.ErroHttp(302, url, ""), None]})
        alfa = cenario.chave(0)
        self.rodar_ok(cenario, "tudo")
        gate_ck = self.gate_ck(self.ultima_run())
        self.assertIs(gate_ck["resultados"][alfa]["tentativa_anterior"]["falha_de_rede_token_pairs"], True)
        self.assertEqual(gate_ck["reavaliados"], [alfa])

    def test_desvio_que_escapa_do_gate_tem_o_tratamento_da_recusa_direta(self):
        url = gate.url_goplus("arbitrum", "0x" + "a1" * 20)
        resultados = {}
        for nome, erro in (("recusa", http_util.HostNaoPermitido("host fora da allowlist deste comando: api.gopluslabs.io")), ("desvio", desvio(302, url))):
            with self.subTest(nome):
                self.trocar_pasta_dados()
                cenario = CenarioReavaliacao({0: [erro, APROVADO]})
                self.rodar_ok(cenario, "tudo")
                run_id = self.ultima_run()
                gate_ck = self.gate_ck(run_id)
                resultado = gate_ck["resultados"][cenario.chave(0)]
                self.assertEqual(resultado["nao_verificado"], ["NV_ERRO_INTERNO"])
                self.assertNotIn("tentativa_anterior", resultado)
                self.assertIs(descobrir.nv_reavaliavel(resultado), False)
                self.assertNotIn(cenario.chave(0), gate_ck["reavaliados"])
                self.assert_verificacao_ok(run_id)
                resultados[nome] = resultado
        self.assertEqual(resultados["recusa"]["erro"], "HostNaoPermitido")
        self.assertEqual(resultados["desvio"]["erro"], TIPO_DESVIO)


class ClienteQueFalha:
    def __init__(self, erro: Exception):
        self.erro = erro

    def get_json(self, url: str, **_opcoes: Any) -> Any:
        raise self.erro

    def post_json(self, url: str, corpo: Any, **_opcoes: Any) -> Any:
        raise self.erro

    def esta_parado(self, _url: str) -> bool:
        return False


class TesteG3hForaDoGateSemMudanca(BaseDescoberta):
    def rodar_estagio_com_falha(self, estagio: str, erro: Exception) -> Tuple[int, str, Any, Any]:
        self.trocar_pasta_dados()
        cenario = CenarioFalso(tokens_padrao())
        extras: List[str] = []
        if estagio == "universo":
            self.assertEqual(self.rodar(cenario, "coletar")[0], 0)
            extras = ["--run-id", self.ultima_run()]
        modulos = cenario.modulos()

        def falhar(*_argumentos: Any, **_opcoes: Any) -> Any:
            raise erro

        if estagio == "coletar":
            modulos["universo"].baixar_coins_list = falhar
        else:
            modulos["universo"].filtrar_u5_u6 = falhar
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = descobrir.main([estagio] + extras + ["--offline", "--fixtures", str(self.fixtures_vazias)], dependencias=modulos)
        run_id = self.ultima_run()
        estado = descobrir.ler_estado(run_id)
        return codigo, saida.getvalue().replace(run_id, "<run_id>"), estado.get("status"), estado["estagios"][estagio].get("estado")

    def test_coletar_e_universo_tratam_o_desvio_como_o_erro_http_302(self):
        url = "https://api.coingecko.com/api/v3/coins/list?include_platform=true"
        for estagio in ("coletar", "universo"):
            with self.subTest(estagio):
                com_desvio = self.rodar_estagio_com_falha(estagio, desvio(302, url))
                com_302 = self.rodar_estagio_com_falha(estagio, http_util.ErroHttp(302, url, ""))
                self.assertEqual(com_desvio, com_302)
                self.assertEqual(com_desvio[0], descobrir.CODIGO_PARCIAL)
                self.assertEqual(com_desvio[3], "parcial")
                self.assertIn("HTTP 302 em api.coingecko.com", com_desvio[1])


class TesteG3hChamadoresForaDoGate(SemRedeReal, CasoComDados):
    def comparar(self, executar: Any) -> Tuple[Any, Any]:
        url = "https://api.dexscreener.com/orders/v1/ethereum/0x" + "ab" * 20
        return executar(ClienteQueFalha(http_util.ErroHttp(302, url, ""))), executar(ClienteQueFalha(desvio(302, url)))

    def test_reconfirmar_continua_nao_verificado_e_descreve_a_allowlist(self):
        membro = {"asset_key": "arbitrum:0x" + "ab" * 20, "definicao_pares": reconfirmar.DEFINICAO_TODOS_OS_PARES}
        com_302, com_desvio = self.comparar(lambda cliente: reconfirmar.reconfirmar(cliente, [membro], PROTOCOLO)[0])
        self.assertEqual(com_302["status"], com_desvio["status"])
        self.assertEqual(com_desvio["status"], reconfirmar.STATUS_NAO_VERIFICADO)
        self.assertEqual(com_302["motivo"], "erro HTTP 302")
        self.assertEqual(com_desvio["motivo"], "host fora da allowlist")

    def test_desfechos_adia_como_com_o_erro_http(self):
        def adiou(cliente: Any) -> bool:
            with self.assertRaises(desfechos._Adiar):
                desfechos._Coletor(cliente, date(2026, 12, 7))._chamar("https://api.coingecko.com/api/v3/coins/x/market_chart", (200,), True)
            return True

        self.assertEqual(self.comparar(adiou), (True, True))

    def test_fontes_de_mercado_snapshot_cenarios_onchain_e_universo_seguem_o_mesmo_fluxo(self):
        promocao = self.comparar(lambda cliente: mercado.promocao_paga(cliente, "ethereum", "0x" + "ab" * 20))
        self.assertTrue(all(comum.eh_sem_dado(registro) for registro in promocao))
        cambio = self.comparar(lambda cliente: cenarios.cambio(cliente, "2026-12-01")["usd_brl"])
        self.assertTrue(all(comum.eh_sem_dado(registro) for registro in cambio))
        self.assertEqual(self.comparar(snapshot._simbolos_top), (None, None))

        def falhas_onchain(cliente: Any) -> List[str]:
            with self.assertRaises(onchain.ErroOnchain) as contexto:
                onchain.chamar(cliente, "ethereum", "eth_blockNumber", [])
            return [falha["tipo"] for falha in contexto.exception.falhas]

        tipos_302, tipos_desvio = self.comparar(falhas_onchain)
        self.assertEqual(tipos_302, tipos_desvio)

        def token_pairs(cliente: Any) -> Tuple[bool, List[Any]]:
            erros: List[Dict[str, Any]] = []
            ok = universo._baixar_token_pairs(cliente, "ethereum", "0x" + "ab" * 20, {}, {}, erros, [])
            return ok, [erro["status"] for erro in erros]

        self.assertEqual(self.comparar(token_pairs), ((False, [302]), (False, [302])))


class TesteG3iNvHostNaoPermitidoNaFicha(CasoGateF):
    def test_desvio_no_investigar_segue_a_regra_da_ficha_sem_mudanca(self):
        cenario = Cenario()
        resultado = self.rodar_na_rede_falsa(cenario, {url_goplus(cenario): (302, DESTINO_FORA)}, modo=gate.MODO_INVESTIGAR)
        self.assertEqual(resultado["nao_verificado"], [NV_HOST_NAO_PERMITIDO])
        self.assertIn(NV_HOST_NAO_PERMITIDO, ficha.NV_SEM_EXPLICACAO_POSSIVEL)
        self.assertIs(ficha.nv_explicavel(NV_HOST_NAO_PERMITIDO, resultado), False)
        self.assertEqual(ficha.checagens_que_nao_rodaram(resultado), [])
        self.assertIn(TEXTO_DA_ORIENTACAO, ficha.ORIENTACAO_NV_HOST_NAO_PERMITIDO)
        dados = {"ficha_id": "ficha-sintetica", "gate": resultado}
        final, motivos = ficha.avaliar_status(dados, ficha.STATUS_SEM_TESE)
        self.assertEqual(final, ficha.STATUS_NAO_INVESTIGAVEL)
        self.assertIn(ficha.ORIENTACAO_NV_HOST_NAO_PERMITIDO, motivos)
        self.assertEqual(ficha.avaliar_status(dados, ficha.STATUS_NAO_INVESTIGAVEL), (ficha.STATUS_NAO_INVESTIGAVEL, []))
        explicado = dict(dados, explicacoes_gate={NV_HOST_NAO_PERMITIDO: "Texto sintético."})
        self.assertEqual(ficha.pendencias_gate(explicado), [])
        self.assertEqual(ficha.avaliar_status(explicado, ficha.STATUS_SEM_TESE), (ficha.STATUS_SEM_TESE, []))
        self.assertEqual(ficha.avaliar_status(explicado, ficha.STATUS_NAO_INVESTIGAVEL), (ficha.STATUS_NAO_INVESTIGAVEL, []))
        final, faltas = ficha.avaliar_status(explicado, ficha.STATUS_TESE)
        self.assertIsNone(final)
        self.assertIn("gate NAO_VERIFICADO em item que explicação não resolve: " + NV_HOST_NAO_PERMITIDO, faltas)
        self.assertIn(ficha.ORIENTACAO_NV_HOST_NAO_PERMITIDO, faltas)
        self.assertEqual(linguagem.ocorrencias_proibidas("\n".join(faltas + motivos)), [])
