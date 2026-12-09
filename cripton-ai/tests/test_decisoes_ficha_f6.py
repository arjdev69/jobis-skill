from __future__ import annotations

import copy
import json
import socket
import unittest
import urllib.request
import urllib.response
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Tuple
from unittest import mock

from apoio import carregar_fixture, resposta_fixture
from test_decisoes_gate_f import DESTINO_FORA, RedeFalsa, SemRedeReal, resposta_http
from test_gate import Cenario
from test_integracao import URL_CAMBIO_AS_OF, CasoIntegracao, executar
from test_snapshot import respostas_coleta

import cenarios
import comum
import ficha
import gate
import http_util
import ledger
import snapshot
import validar_ficha

Falha = Callable[[str], urllib.response.addinfourl]

HOST_GOPLUS = "api.gopluslabs.io"
DESTINO_EM_OUTRO_HOST_DA_ALLOWLIST_PARA_O_GOPLUS = "https://api.honeypot.is/v2/destino-sintetico"
DESTINO_EM_OUTRO_HOST_DA_ALLOWLIST_PARA_O_HONEYPOT = "https://api.gopluslabs.io/api/v1/destino-sintetico"
LOCATION_MALFORMADO = "https://[desvio.invalid/caminho"
CHAMADAS_RPC_DA_IDENTIDADE = 4
STATUS_FORCADO_PELA_FALHA = "não investigável"
PREFIXOS_ORIGINAIS = (("horizonte_meses",), ("cobertura",), ("gate", "chamadas"), ("invalidacoes", "[]", "limiar"))
METADADOS_ESPERADOS = {
    ("gate", "etapas", "G3", "brutos", "orcamento_goplus_antes"),
    ("gate", "etapas", "G3", "brutos", "code_do_cache_descartado"),
    ("gate", "etapas", "G3", "brutos", "erro_http", "status"),
    ("gate", "etapas", "G4", "brutos", "erro_http", "status"),
    ("gate", "etapas", "G5", "brutos", "erro_http", "status"),
    ("gate", "etapas", "G0", "brutos", "erro_rpc", "[]", "erro_http", "status"),
    ("gate", "etapas", "G0", "brutos", "erro_rpc", "[]", "codigo"),
}


def falha_de_status(codigo: int) -> Falha:
    return lambda url: resposta_http(url, codigo, b'{"message": "indisponivel"}', {"Content-Type": "application/json"})


def falha_de_desvio(codigo: int, destino: str) -> Falha:
    return lambda url: resposta_http(url, codigo, b"", {"Location": destino, "Content-Length": "0"})


def falha_de_tempo_esgotado() -> Falha:
    def falhar(_url: str) -> urllib.response.addinfourl:
        raise socket.timeout("tempo esgotado sintético")

    return falhar


def falha_jsonrpc(codigo: int) -> Falha:
    corpo = json.dumps({"jsonrpc": "2.0", "id": 1, "error": {"code": codigo, "message": "erro sintético"}}).encode("utf-8")
    return lambda url: resposta_http(url, 200, corpo, {"Content-Type": "application/json"})


def rpc(rede: str, indice: int = 0) -> str:
    return comum.REDES[rede]["rpcs"][indice]


def falha_numero(caminho: str) -> str:
    return f"(a) número sem source_url e observed_at em {caminho}"


def url_dex_pares(cenario: Cenario) -> str:
    return snapshot.URL_DEX_PARES.format(chain=comum.REDES[cenario.rede]["dexscreener"], endereco=cenario.endereco)


class RedeComFalhas(RedeFalsa):
    def __init__(self, respostas: List[Dict[str, Any]], falhas: Dict[str, Tuple[int, Falha]]):
        super().__init__(respostas, {}, {})
        self.falhas = dict(falhas)
        self.vezes: Dict[str, int] = {}

    def https_open(self, pedido: urllib.request.Request) -> urllib.response.addinfourl:
        url = pedido.full_url
        vez = self.vezes.get(url, 0)
        self.vezes[url] = vez + 1
        if url in self.falhas and vez >= self.falhas[url][0]:
            self.pedidos.append(url)
            return self.falhas[url][1](url)
        return super().https_open(pedido)


class CasoFichaComFalhaNoGate(SemRedeReal, CasoIntegracao):
    def coletar_com_falhas(
        self,
        falhas_de: Callable[[Cenario], Dict[str, Tuple[int, Falha]]],
        rede: str = "ethereum",
        hosts_recusados: FrozenSet[str] = frozenset(),
        cache_do_dia: Optional[Callable[[Cenario], Dict[str, Any]]] = None,
    ) -> str:
        self.rodar(ficha, "config", "--ordem-usd", "500", "--limite-perda-pct", "50")
        cenario = Cenario(rede=rede)
        respostas = respostas_coleta(cenario)
        respostas.append(resposta_fixture(URL_CAMBIO_AS_OF, carregar_fixture("cenarios", "cambio_dia_util.json")))
        self.usar_fixtures(respostas)
        rede_falsa = RedeComFalhas(respostas, falhas_de(cenario))
        permitidos = http_util.HOSTS_DESCOBERTA - hosts_recusados
        guardadas = cache_do_dia(cenario) if cache_do_dia is not None else {}

        def criar(_argumentos: Any) -> snapshot.ClienteRegistrado:
            cliente = snapshot.ClienteRegistrado(hosts_permitidos=permitidos, usar_cache=bool(guardadas), dormir=lambda _segundos: None)
            cliente._opener.add_handler(rede_falsa)
            for url, dados in guardadas.items():
                registro = {"status": 200, "dados": dados, "sha256": "0" * 64, "observed_at": comum.agora_utc(), "url": url}
                cliente._gravar_cache(comum.sha256_texto(f"GET {url} "), registro)
            return cliente

        with mock.patch.object(snapshot, "_criar_cliente", criar):
            self.rodar(snapshot, "coletar", f"{cenario.rede}:{cenario.endereco}", "--origem", "amigo")
        self.assertEqual(rede_falsa.inesperados, [])
        prefixo = comum.para_datetime(comum.agora_utc()).strftime("%Y%m%dT%H%M%SZ")
        ficha_id = f"{prefixo}-{cenario.rede}-{cenario.endereco[2:10]}"
        self.rodar(cenarios, "calcular", "--ficha", ficha_id)
        self.rodar(ficha, "iniciar", ficha_id, "--modelo", "m")
        return ficha_id

    def etapa(self, ficha_id: str, nome: str) -> Dict[str, Any]:
        return self.ler_ficha(ficha_id)["gate"]["etapas"][nome]

    def fechar(self, ficha_id: str, status: str = STATUS_FORCADO_PELA_FALHA) -> Tuple[int, List[str]]:
        self.rodar(ficha, "status", ficha_id, status)
        self.rodar(ficha, "render", ficha_id)
        codigo, saida, erro = executar(validar_ficha, [ficha_id])
        falhas = [linha[2:] for linha in (saida + erro).splitlines() if linha.startswith("- ")]
        return codigo, falhas

    def registrar(self, ficha_id: str) -> int:
        codigo, saida, erro = executar(ledger, ["registrar", ficha_id])
        self.saidas.append(saida + erro)
        return codigo

    def assert_fecha_e_entra_no_livro(self, ficha_id: str, status: str = STATUS_FORCADO_PELA_FALHA) -> None:
        codigo, falhas = self.fechar(ficha_id, status)
        self.assertEqual((codigo, falhas), (0, []))
        self.assertEqual(self.registrar(ficha_id), 0, self.saidas[-1])
        self.assertTrue((self.dados / "fichas" / ficha_id / "congelada.json").exists())
        self.assertEqual(self.ler_ficha(ficha_id)["status"], status)

    def assert_etapa_sem_resposta(self, registro: Dict[str, Any], nao_verificado: List[str], erro_http: Dict[str, Any]) -> None:
        self.assertIsNone(registro["observed_at"])
        self.assertEqual(registro["nao_verificado"], nao_verificado)
        for chave, esperado in erro_http.items():
            self.assertEqual(registro["brutos"]["erro_http"][chave], esperado, chave)


class TesteG3SemRespostaFechaEEntraNoLivro(CasoFichaComFalhaNoGate):
    def test_g3_redirecionado_para_fora_da_allowlist(self):
        ficha_id = self.coletar_com_falhas(lambda c: {gate.url_goplus(c.rede, c.endereco): (0, falha_de_desvio(302, DESTINO_FORA))})
        g3 = self.etapa(ficha_id, "G3")
        self.assert_etapa_sem_resposta(g3, [gate.NV_HOST_NAO_PERMITIDO], {"tipo": "RedirecionamentoForaDaAllowlist", "status": 302})
        self.assertEqual(g3["brutos"]["orcamento_goplus_antes"], 1)
        self.assertEqual(self.ler_ficha(ficha_id)["gate"]["chamadas"]["goplus"], 1)
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_g3_recusa_direta_pela_allowlist(self):
        ficha_id = self.coletar_com_falhas(lambda c: {}, hosts_recusados=frozenset({HOST_GOPLUS}))
        g3 = self.etapa(ficha_id, "G3")
        self.assert_etapa_sem_resposta(g3, [gate.NV_HOST_NAO_PERMITIDO], {"tipo": "HostNaoPermitido", "status": None})
        self.assertEqual(g3["brutos"]["orcamento_goplus_antes"], 1)
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_g3_503(self):
        ficha_id = self.coletar_com_falhas(lambda c: {gate.url_goplus(c.rede, c.endereco): (0, falha_de_status(503))})
        g3 = self.etapa(ficha_id, "G3")
        self.assert_etapa_sem_resposta(g3, [gate.NV_ERRO_REDE], {"tipo": "ErroHttp", "status": 503})
        self.assertEqual(g3["brutos"]["orcamento_goplus_antes"], 1)
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_g3_redirecionado_para_outro_host_da_allowlist(self):
        ficha_id = self.coletar_com_falhas(
            lambda c: {gate.url_goplus(c.rede, c.endereco): (0, falha_de_desvio(302, DESTINO_EM_OUTRO_HOST_DA_ALLOWLIST_PARA_O_GOPLUS))}
        )
        g3 = self.etapa(ficha_id, "G3")
        self.assert_etapa_sem_resposta(g3, [gate.NV_ERRO_REDE], {"tipo": "ErroHttp", "status": 302})
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_g3_tempo_esgotado(self):
        ficha_id = self.coletar_com_falhas(lambda c: {gate.url_goplus(c.rede, c.endereco): (0, falha_de_tempo_esgotado())})
        g3 = self.etapa(ficha_id, "G3")
        self.assert_etapa_sem_resposta(g3, [gate.NV_ERRO_REDE], {"tipo": "ErroHttp", "status": None})
        self.assertEqual(g3["brutos"]["orcamento_goplus_antes"], 1)
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_g3_limite_seguido_para_o_host(self):
        ficha_id = self.coletar_com_falhas(lambda c: {gate.url_goplus(c.rede, c.endereco): (0, falha_de_status(429))})
        g3 = self.etapa(ficha_id, "G3")
        self.assert_etapa_sem_resposta(g3, [gate.NV_GOPLUS_LIMITE], {"tipo": "HostParado", "status": None})
        self.assertEqual(g3["brutos"]["orcamento_goplus_antes"], 1)
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_g3_com_code_do_cache_descartado_e_nova_consulta_sem_resposta(self):
        ficha_id = self.coletar_com_falhas(
            lambda c: {gate.url_goplus(c.rede, c.endereco): (0, falha_de_status(503))},
            cache_do_dia=lambda c: {gate.url_goplus(c.rede, c.endereco): {"code": 2, "message": "resposta sintética", "result": {}}},
        )
        g3 = self.etapa(ficha_id, "G3")
        self.assert_etapa_sem_resposta(g3, [gate.NV_ERRO_REDE], {"tipo": "ErroHttp", "status": 503})
        self.assertEqual(g3["brutos"]["code_do_cache_descartado"], 2)
        self.assertEqual(g3["brutos"]["orcamento_goplus_antes"], 1)
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_g3_com_location_malformado(self):
        ficha_id = self.coletar_com_falhas(lambda c: {gate.url_goplus(c.rede, c.endereco): (0, falha_de_desvio(302, LOCATION_MALFORMADO))})
        g3 = self.etapa(ficha_id, "G3")
        self.assert_etapa_sem_resposta(g3, [gate.NV_ERRO_REDE], {"tipo": "ErroHttp", "status": 302})
        self.assertEqual(g3["brutos"]["orcamento_goplus_antes"], 1)
        self.assert_fecha_e_entra_no_livro(ficha_id)


class TesteG4SemRespostaFechaEEntraNoLivro(CasoFichaComFalhaNoGate):
    def test_g4_503(self):
        ficha_id = self.coletar_com_falhas(lambda c: {gate.url_honeypot(c.rede, c.endereco): (0, falha_de_status(503))})
        self.assert_etapa_sem_resposta(self.etapa(ficha_id, "G4"), [gate.NV_ERRO_REDE], {"tipo": "ErroHttp", "status": 503})
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_g4_redirecionado_para_fora_da_allowlist(self):
        ficha_id = self.coletar_com_falhas(lambda c: {gate.url_honeypot(c.rede, c.endereco): (0, falha_de_desvio(302, DESTINO_FORA))})
        self.assert_etapa_sem_resposta(
            self.etapa(ficha_id, "G4"), [gate.NV_HOST_NAO_PERMITIDO], {"tipo": "RedirecionamentoForaDaAllowlist", "status": 302}
        )
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_g4_redirecionado_para_outro_host_da_allowlist(self):
        ficha_id = self.coletar_com_falhas(
            lambda c: {gate.url_honeypot(c.rede, c.endereco): (0, falha_de_desvio(307, DESTINO_EM_OUTRO_HOST_DA_ALLOWLIST_PARA_O_HONEYPOT))}
        )
        self.assert_etapa_sem_resposta(self.etapa(ficha_id, "G4"), [gate.NV_ERRO_REDE], {"tipo": "ErroHttp", "status": 307})
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_g4_com_location_malformado(self):
        ficha_id = self.coletar_com_falhas(lambda c: {gate.url_honeypot(c.rede, c.endereco): (0, falha_de_desvio(301, LOCATION_MALFORMADO))})
        self.assert_etapa_sem_resposta(self.etapa(ficha_id, "G4"), [gate.NV_ERRO_REDE], {"tipo": "ErroHttp", "status": 301})
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_g3_g4_e_g5_em_503_na_mesma_ficha(self):
        ficha_id = self.coletar_com_falhas(
            lambda c: {
                gate.url_goplus(c.rede, c.endereco): (0, falha_de_status(503)),
                gate.url_honeypot(c.rede, c.endereco): (0, falha_de_status(503)),
                gate.url_sourcify(c.rede, c.endereco): (0, falha_de_status(503)),
            }
        )
        for nome in ("G3", "G4", "G5"):
            self.assertEqual(self.etapa(ficha_id, nome)["brutos"]["erro_http"]["status"], 503, nome)
        self.assertIsNone(self.etapa(ficha_id, "G5")["brutos"]["is_open_source_goplus"])
        self.assert_fecha_e_entra_no_livro(ficha_id)


class TesteDadoDoAtivoEmEtapaQueFalhou(CasoFichaComFalhaNoGate):
    def assert_decimais_com_a_fonte_do_coingecko(self, ficha_id: str) -> None:
        g0 = self.etapa(ficha_id, "G0")
        self.assertIsNone(g0["observed_at"])
        fonte = next(item for item in self.ler_ficha(ficha_id)["identidade"]["fontes"] if item.get("fonte") == "coingecko")
        self.assertEqual(g0["brutos"]["decimais_coingecko"], {"valor": 18, "source_url": fonte["source_url"], "observed_at": fonte["observed_at"]})
        self.assertTrue(fonte["source_url"].startswith("https://api.coingecko.com/"))
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_g0_com_a_rpc_em_503_grava_os_decimais_com_a_fonte_do_coingecko(self):
        ficha_id = self.coletar_com_falhas(lambda c: {rpc(c.rede): (CHAMADAS_RPC_DA_IDENTIDADE, falha_de_status(503))})
        g0 = self.etapa(ficha_id, "G0")
        self.assertEqual(g0["nao_verificado"], [gate.NV_ERRO_REDE])
        self.assertEqual(g0["brutos"]["erro_rpc"][0]["erro_http"]["status"], 503)
        self.assert_decimais_com_a_fonte_do_coingecko(ficha_id)

    def test_g0_com_codigo_jsonrpc_grava_os_decimais_com_a_fonte_do_coingecko(self):
        ficha_id = self.coletar_com_falhas(lambda c: {rpc(c.rede): (CHAMADAS_RPC_DA_IDENTIDADE, falha_jsonrpc(-32000))})
        self.assertEqual(self.etapa(ficha_id, "G0")["brutos"]["erro_rpc"][0]["codigo"], -32000)
        self.assert_decimais_com_a_fonte_do_coingecko(ficha_id)

    def test_g0_com_rpcs_mistas_grava_os_decimais_com_a_fonte_do_coingecko(self):
        ficha_id = self.coletar_com_falhas(
            lambda c: {
                rpc(c.rede, 0): (CHAMADAS_RPC_DA_IDENTIDADE, falha_de_desvio(302, DESTINO_FORA)),
                rpc(c.rede, 1): (0, falha_jsonrpc(-32603)),
            },
            rede="base",
        )
        erro_rpc = self.etapa(ficha_id, "G0")["brutos"]["erro_rpc"]
        self.assertEqual(erro_rpc[0]["erro_http"]["status"], 302)
        self.assertEqual(erro_rpc[1]["codigo"], -32603)
        self.assert_decimais_com_a_fonte_do_coingecko(ficha_id)

    def test_g5_503_com_o_goplus_provando_codigo_aberto_aprova_e_entra_no_livro(self):
        ficha_id = self.coletar_com_falhas(lambda c: {gate.url_sourcify(c.rede, c.endereco): (0, falha_de_status(503))})
        g3 = self.etapa(ficha_id, "G3")
        g5 = self.etapa(ficha_id, "G5")
        self.assertIsNone(g5["observed_at"])
        self.assertEqual(g5["estado"], gate.ESTADO_OK)
        self.assertEqual(g5["brutos"]["erro_http"]["status"], 503)
        self.assertEqual(g5["brutos"]["is_open_source_goplus"], {"valor": 1, "source_url": g3["source_url"], "observed_at": g3["observed_at"]})
        self.assertTrue(g3["source_url"].startswith(f"https://{HOST_GOPLUS}/"))
        self.assertIsNotNone(g3["observed_at"])
        self.assertEqual(self.ler_ficha(ficha_id)["gate"]["veredito"], "APROVADO")
        self.assert_fecha_e_entra_no_livro(ficha_id, "sem tese")

    def test_dex_screener_sem_resposta_grava_n_pares_sem_dado_e_entra_no_livro(self):
        ficha_id = self.coletar_com_falhas(lambda c: {url_dex_pares(c): (0, falha_de_status(503))})
        g1 = self.etapa(ficha_id, "G1")
        self.assertIsNone(g1["observed_at"])
        self.assertEqual(g1["nao_verificado"], [gate.NV_LIQUIDEZ])
        self.assertEqual(g1["brutos"]["n_pares"], comum.sem_dado(gate.MOTIVO_PARES_SEM_RESPOSTA, g1["source_url"]))
        self.assertEqual(g1["brutos"]["motivo"], "consulta de pares sem resposta")
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_numero_de_dado_do_ativo_posto_a_mao_numa_etapa_que_falhou_continua_recusado(self):
        ficha_id = self.coletar_com_falhas(lambda c: {gate.url_goplus(c.rede, c.endereco): (0, falha_de_desvio(302, DESTINO_FORA))})
        caminho = self.dados / "fichas" / ficha_id / "ficha.json"
        dados = comum.ler_json(caminho)
        brutos = dados["gate"]["etapas"]["G3"]["brutos"]
        brutos["maior_holder_pct"] = 42.5
        brutos["concentracao"] = {"top10_pct": 80.0, "n_contados": 10}
        brutos["taxa_venda_pct"] = 3
        brutos["erro_http"]["liquidez_usd"] = 1500.0
        caminho.write_text(json.dumps(dados, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        codigo, falhas = self.fechar(ficha_id)
        self.assertEqual(codigo, 1)
        self.assertEqual(
            sorted(falhas),
            sorted(
                [
                    falha_numero(f"gate.etapas.G3.brutos.{campo}")
                    for campo in ("maior_holder_pct", "concentracao.top10_pct", "concentracao.n_contados", "taxa_venda_pct", "erro_http.liquidez_usd")
                ]
                + [validar_ficha.MENSAGEM_GATE_DIVERGE_DO_SNAPSHOT]
            ),
        )
        self.assertEqual(self.registrar(ficha_id), ficha.CODIGO_VALIDACAO)


class TesteFichaSemFalhaNaoMuda(CasoFichaComFalhaNoGate):
    def test_ficha_sem_falha_tem_o_mesmo_resultado_antes_e_depois(self):
        ficha_id = self.coletar_com_falhas(lambda c: {})
        self.rodar(ficha, "status", ficha_id, "sem tese")
        self.rodar(ficha, "render", ficha_id)
        dados = self.ler_ficha(ficha_id)
        markdown = (self.dados / "fichas" / ficha_id / "ficha.md").read_text(encoding="utf-8")
        for nome in ("G0", "G3", "G4", "G5"):
            self.assertIsNotNone(dados["gate"]["etapas"][nome]["observed_at"], nome)
        alterada = copy.deepcopy(dados)
        alterada["snapshot"]["numero_solto"] = 7
        depois = [validar_ficha.validar_conteudo(dados, markdown), validar_ficha.validar_conteudo(alterada, markdown)]
        with mock.patch.object(validar_ficha, "PROVENIENCIA_DISPENSADA", PREFIXOS_ORIGINAIS):
            antes = [validar_ficha.validar_conteudo(dados, markdown), validar_ficha.validar_conteudo(alterada, markdown)]
        self.assertEqual(depois, antes)
        self.assertEqual(depois[0], [])
        self.assertIn(falha_numero("snapshot.numero_solto"), depois[1])
        self.assertEqual(dados["gate"]["etapas"]["G3"]["brutos"]["orcamento_goplus_antes"], 1)
        self.assert_fecha_e_entra_no_livro_sem_novo_status(ficha_id)

    def assert_fecha_e_entra_no_livro_sem_novo_status(self, ficha_id: str) -> None:
        codigo, saida, erro = executar(validar_ficha, [ficha_id])
        self.assertEqual(codigo, 0, saida + erro)
        self.assertEqual(self.registrar(ficha_id), 0, self.saidas[-1])


class TesteCaminhosExatosDosMetadadosDeFalha(unittest.TestCase):
    def test_lista_dispensada_traz_so_os_metadados_de_falha_com_caminho_exato(self):
        self.assertEqual(set(validar_ficha.METADADOS_DE_FALHA_DO_GATE), METADADOS_ESPERADOS)
        self.assertEqual(len(validar_ficha.METADADOS_DE_FALHA_DO_GATE), len(METADADOS_ESPERADOS))
        self.assertEqual(tuple(validar_ficha.PROVENIENCIA_DISPENSADA[: len(PREFIXOS_ORIGINAIS)]), PREFIXOS_ORIGINAIS)
        self.assertEqual(set(validar_ficha.PROVENIENCIA_DISPENSADA[len(PREFIXOS_ORIGINAIS) :]), METADADOS_ESPERADOS)
        for caminho in validar_ficha.METADADOS_DE_FALHA_DO_GATE:
            self.assertEqual(caminho[:2], ("gate", "etapas"))
            self.assertEqual(caminho[3], "brutos")
            self.assertIn(caminho[-1], ("status", "codigo", "orcamento_goplus_antes", "code_do_cache_descartado"))

    def test_caminho_exato_nao_vale_como_prefixo(self):
        for caminho in METADADOS_ESPERADOS:
            with self.subTest(caminho=caminho):
                concreto = tuple(0 if parte == "[]" else parte for parte in caminho)
                self.assertTrue(validar_ficha.dispensado(concreto))
                self.assertFalse(validar_ficha.dispensado(concreto + ("valor",)))
                self.assertFalse(validar_ficha.dispensado(concreto[:-1]))
                self.assertFalse(validar_ficha.dispensado(concreto[:-1] + ("percentual",)))
        self.assertTrue(validar_ficha.dispensado(("gate", "etapas", "G0", "brutos", "erro_rpc", 7, "codigo")))
        self.assertFalse(validar_ficha.dispensado(("gate", "etapas", "G0", "brutos", "erro_rpc", "[7]", "codigo")))
        self.assertTrue(validar_ficha.dispensado(("cobertura", "campos_com_dado")))
        self.assertTrue(validar_ficha.dispensado(("gate", "chamadas", "goplus")))

    def test_chave_de_objeto_com_colchete_nao_vale_como_indice_de_lista(self):
        dados = {
            "invalidacoes": {"[0]": {"limiar": 3}},
            "gate": {
                "etapas": {
                    "G0": {
                        "observed_at": None,
                        "brutos": {
                            "erro_rpc": {
                                "[liquidez_usd]": {"codigo": 1234567.89, "erro_http": {"status": 98765}},
                                "[]": {"codigo": 5},
                                "[3]": {"erro_http": {"status": 503}},
                            }
                        },
                    }
                }
            },
        }
        esperadas = [
            "invalidacoes.[0].limiar",
            "gate.etapas.G0.brutos.erro_rpc.[liquidez_usd].codigo",
            "gate.etapas.G0.brutos.erro_rpc.[liquidez_usd].erro_http.status",
            "gate.etapas.G0.brutos.erro_rpc.[].codigo",
            "gate.etapas.G0.brutos.erro_rpc.[3].erro_http.status",
        ]
        self.assertEqual(sorted(validar_ficha.checar_numeros(dados)), sorted(falha_numero(caminho) for caminho in esperadas))
        em_lista = {
            "invalidacoes": [{"limiar": 3}],
            "gate": {"etapas": {"G0": {"observed_at": None, "brutos": {"erro_rpc": [{"codigo": 5, "erro_http": {"status": 503}}, {"codigo": -32000}]}}}},
        }
        self.assertEqual(validar_ficha.checar_numeros(em_lista), [])
        self.assertEqual(
            validar_ficha.checar_numeros({"cobertura": {"[x]": 2}, "gate": {"chamadas": {"[y]": 1}}}),
            [],
        )

    def test_mesmo_campo_fora_do_caminho_exato_continua_recusado(self):
        dados = {
            "erro_http": {"status": 503},
            "snapshot": {"erro_http": {"status": 503}, "orcamento_goplus_antes": 1},
            "gate": {
                "erro_http": {"status": 503},
                "orcamento_goplus_antes": 1,
                "etapas": {
                    "G0": {"brutos": {"erro_http": {"status": 503}, "codigo": 3, "falhas_rpc": [{"codigo": 3}]}},
                    "G1": {"brutos": {"erro_http": {"status": 503}, "erro_rpc": [{"codigo": 3, "erro_http": {"status": 503}}]}},
                    "G2": {"brutos": {"orcamento_goplus_antes": 1}},
                    "G3": {
                        "erro_http": {"status": 503},
                        "brutos": {
                            "erro_rpc": [{"codigo": -32000, "erro_http": {"status": 503}}],
                            "proxy": {"erro_rpc": [{"codigo": -32000, "erro_http": {"status": 503}}], "erro_http": {"status": 503}},
                            "erro_http": {"status": {"valor": 503}},
                        },
                    },
                    "G4": {"brutos": {"orcamento_goplus_antes": 1, "erro_rpc": [{"codigo": 3}]}},
                    "G5": {"brutos": {"erro_http": {"causa": 1}}},
                },
            },
        }
        esperadas = [
            "erro_http.status",
            "snapshot.erro_http.status",
            "snapshot.orcamento_goplus_antes",
            "gate.erro_http.status",
            "gate.orcamento_goplus_antes",
            "gate.etapas.G0.brutos.erro_http.status",
            "gate.etapas.G0.brutos.codigo",
            "gate.etapas.G0.brutos.falhas_rpc[0].codigo",
            "gate.etapas.G1.brutos.erro_http.status",
            "gate.etapas.G1.brutos.erro_rpc[0].codigo",
            "gate.etapas.G1.brutos.erro_rpc[0].erro_http.status",
            "gate.etapas.G2.brutos.orcamento_goplus_antes",
            "gate.etapas.G3.erro_http.status",
            "gate.etapas.G3.brutos.erro_rpc[0].codigo",
            "gate.etapas.G3.brutos.erro_rpc[0].erro_http.status",
            "gate.etapas.G3.brutos.proxy.erro_rpc[0].codigo",
            "gate.etapas.G3.brutos.proxy.erro_rpc[0].erro_http.status",
            "gate.etapas.G3.brutos.proxy.erro_http.status",
            "gate.etapas.G3.brutos.erro_http.status.valor",
            "gate.etapas.G4.brutos.orcamento_goplus_antes",
            "gate.etapas.G4.brutos.erro_rpc[0].codigo",
            "gate.etapas.G5.brutos.erro_http.causa",
        ]
        self.assertEqual(sorted(validar_ficha.checar_numeros(dados)), sorted(falha_numero(caminho) for caminho in esperadas))


if __name__ == "__main__":
    unittest.main()
