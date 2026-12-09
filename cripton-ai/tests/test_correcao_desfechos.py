from __future__ import annotations

import io
import json
import shutil
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from apoio import resposta_fixture

import comum
import desfechos
import http_util
import protocolo as modulo_protocolo
from test_desfechos import (
    CHAVE_A,
    CHAVE_B,
    CHAVE_C,
    ENDERECO_C,
    PROTOCOLO_ATUAL,
    RUN_ID,
    SHA_PROTOCOLO_ATUAL,
    BaseDesfechos,
    serie,
    url_dex,
    url_serie,
)

URL_MARKETS = "https://api.coingecko.com/api/v3/coins/markets"
OBSERVADO_T0 = "2026-08-31T12:00:00Z"
ENDERECO_OUTRO = "0x" + "77" * 20


def url_tokens_v1(chain: str, endereco: str) -> str:
    return f"https://api.dexscreener.com/tokens/v1/{chain}/{endereco}"


def respostas_dex(endereco: str, dados=None, arquivo=None) -> list:
    return [
        resposta_fixture(url_tokens_v1("ethereum", endereco), dados, arquivo=arquivo),
        resposta_fixture(url_dex("ethereum", endereco), dados, arquivo=arquivo),
    ]


def par_sintetico(endereco_base: str, endereco_cotacao: str, liquidez_usd: float, liquidez_cotacao: float, rotulo, digitos: str) -> dict:
    return {
        "chainId": "ethereum",
        "dexId": "uniswap",
        "labels": [rotulo] if rotulo else None,
        "pairAddress": "0x" + digitos * 20,
        "baseToken": {"address": endereco_base, "symbol": "SINT", "name": "Sintetico"},
        "quoteToken": {"address": endereco_cotacao, "symbol": "WETH"},
        "priceUsd": "0.001",
        "priceNative": "0.000001",
        "liquidity": {"usd": liquidez_usd, "base": 1000.0, "quote": liquidez_cotacao},
        "txns": {"h24": {"buys": 12, "sells": 11}, "h1": {"buys": 1, "sells": 1}},
        "volume": {"h24": 1000.0},
        "priceChange": {"h1": 0.1, "h24": 1.0},
        "pairCreatedAt": 1700000000000,
    }


def executar(argumentos: list) -> tuple:
    saida = io.StringIO()
    erro = io.StringIO()
    with redirect_stdout(saida), redirect_stderr(erro):
        codigo = desfechos.main(argumentos)
    return codigo, saida.getvalue(), erro.getvalue()


class ClienteDeRoteiro(http_util.Cliente):
    def __init__(self, roteiro: dict):
        super().__init__(offline=False, hosts_permitidos=desfechos.HOSTS_DESFECHOS, dormir=lambda _segundos: None)
        self.roteiro = roteiro
        self.pedidos: list = []

    def _executar_rede(self, metodo, url, corpo, timeout):
        self.pedidos.append(url)
        passos = self.roteiro[url]
        status, dados = passos.pop(0) if len(passos) > 1 else passos[0]
        return status, json.dumps(dados).encode("utf-8")


class TesteRespostaForaDoFormato(BaseDesfechos):
    def setUp(self):
        super().setUp()
        self.definir_agora("2026-12-01T12:00:00Z")

    def assert_adiado(self, resumo):
        self.assertEqual(resumo["adiadas"], 1, resumo)
        self.assertEqual(resumo["gravadas"], 0, resumo)
        self.assertTrue(resumo["parcial"])
        self.assertEqual(self.linhas_desfechos(), [])
        devidos = [(item["asset_key"], item["horizonte_meses"]) for item in desfechos.pendentes(comum.hoje_utc()) if item["data_alvo"] <= comum.hoje_utc()]
        self.assertEqual(len(devidos), 1)

    def coletar_dex(self, dados):
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 1.0)])
        return desfechos.coletar(self.cliente(respostas_dex(ENDERECO_C, dados)), comum.hoje_utc())

    def test_dex_200_com_objeto_de_erro_fica_adiado(self):
        self.assert_adiado(self.coletar_dex({"error": "x"}))

    def test_dex_200_no_formato_antigo_com_pairs_nulo_fica_adiado(self):
        self.assert_adiado(self.coletar_dex({"schemaVersion": "1.0.0", "pairs": None}))

    def test_dex_200_com_item_que_nao_e_objeto_fica_adiado(self):
        self.assert_adiado(self.coletar_dex(["x"]))

    def test_dex_200_com_lista_de_objetos_sem_forma_de_par_fica_adiado(self):
        self.assert_adiado(self.coletar_dex([{"foo": 1}]))

    def test_dex_200_com_base_token_que_nao_e_objeto_fica_adiado(self):
        self.assert_adiado(self.coletar_dex([{"baseToken": "x"}]))

    def test_linha_morta_traz_o_preco_t0_rastreavel_de_t0(self):
        resumo = self.coletar_dex([])
        self.assertEqual((resumo["morto"], resumo["provisorias"]), (0, 1), resumo)
        self.definir_agora("2026-12-02T12:00:00Z")
        resumo = desfechos.coletar(self.cliente(respostas_dex(ENDERECO_C, [])), comum.hoje_utc())
        self.assertEqual(resumo["morto"], 1, resumo)
        linha = self.por_chave(CHAVE_C)
        self.assertEqual(linha["estado"], "morto")
        self.assertEqual(linha["preco_t0"]["valor"], 1.0)
        self.assertEqual(linha["preco_t0"]["observed_at"], "2026-08-31T12:00:00Z")
        self.assertEqual(linha["preco_t0"]["source_url"], URL_MARKETS)
        self.assertEqual(linha["preco_t0"]["artefato"], "u_t/" + RUN_ID)
        self.assertNotEqual(linha["preco_t0"]["observed_at"], linha["preco_t"]["observed_at"])

    def test_dex_200_com_corpo_que_nao_e_json_fica_adiado_e_cli_sai_com_tres(self):
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 1.0)])
        pasta = self.criar_fixtures(respostas_dex(ENDERECO_C, arquivo="pagina.html"))
        (Path(pasta) / "pagina.html").write_text("<!DOCTYPE html><title>Just a moment...</title>", encoding="utf-8")
        codigo, saida, _erro = executar(["coletar", "--offline", "--fixtures", str(pasta)])
        self.assertEqual(codigo, 3, saida)
        self.assertIn("adiadas 1", saida)
        self.assertEqual(self.linhas_desfechos(), [])
        cliente = http_util.Cliente(offline=True, fixtures=pasta, hosts_permitidos=desfechos.HOSTS_DESFECHOS)
        self.assert_adiado(desfechos.coletar(cliente, comum.hoje_utc()))

    def test_market_chart_200_fora_do_formato_fica_adiado(self):
        self.definir_agora("2026-12-07T12:00:00Z")
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        cliente = self.cliente(
            [
                resposta_fixture(url_serie("tok-a", 8), {"status": {"error_code": 500, "error_message": "x"}}),
                resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 100000.0})),
            ]
        )
        self.assert_adiado(desfechos.coletar(cliente, comum.hoje_utc()))

    def test_serie_do_bitcoin_fora_do_formato_fica_adiada(self):
        self.definir_agora("2026-12-07T12:00:00Z")
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        cliente = self.cliente(
            [
                resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 2.0})),
                resposta_fixture(url_serie("bitcoin", 8), {"prices": None}),
            ]
        )
        self.assert_adiado(desfechos.coletar(cliente, comum.hoje_utc()))

    def test_resposta_fora_do_formato_guardada_no_cache_e_pedida_de_novo(self):
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 1.0)])
        roteiro = {
            url_tokens_v1("ethereum", ENDERECO_C): [(200, {"error": "x"}), (200, [])],
            url_dex("ethereum", ENDERECO_C): [(200, {"error": "x"}), (200, [])],
        }
        primeiro = ClienteDeRoteiro(roteiro)
        self.assertEqual(desfechos.coletar(primeiro, comum.hoje_utc())["adiadas"], 1)
        segundo = ClienteDeRoteiro(roteiro)
        resumo = desfechos.coletar(segundo, comum.hoje_utc())
        self.assertEqual((resumo["gravadas"], resumo["provisorias"], resumo["adiadas"]), (0, 1, 0), resumo)
        self.assertEqual(segundo.pedidos, [url_dex("ethereum", ENDERECO_C)])


class TesteCadeiaDosDesfechosConferida(BaseDesfechos):
    def preparar(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0), self.membro(CHAVE_B, "tok-b", 1.0)])
        cliente = self.cliente(
            [
                resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 3.0})),
                resposta_fixture(url_serie("tok-b", 8), serie({"2026-11-30": 1.0})),
                resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 100000.0})),
            ]
        )
        desfechos.coletar(cliente, comum.hoje_utc())
        self.assertEqual(len(self.linhas_desfechos()), 2)
        return desfechos.caminho_desfechos()

    def assert_comandos_saem_com_um(self, caminho):
        bytes_antes = caminho.read_bytes()
        with self.assertRaises(ValueError):
            desfechos.resumir(comum.hoje_utc())
        with self.assertRaises(ValueError):
            desfechos.pendentes(comum.hoje_utc())
        for argumentos in (["resumo"], ["pendentes"], ["coletar", "--offline", "--fixtures", str(self.criar_fixtures([]))]):
            codigo, saida, erro = executar(argumentos)
            self.assertEqual(codigo, 1, (argumentos, saida, erro))
            self.assertIn("desfechos.jsonl", erro)
        self.assertEqual(caminho.read_bytes(), bytes_antes)

    def test_campo_adulterado_bloqueia_leitura(self):
        caminho = self.preparar()
        texto = caminho.read_text(encoding="utf-8")
        adulterado = texto.replace('"evento":false', '"evento":true', 1)
        self.assertNotEqual(adulterado, texto)
        caminho.write_text(adulterado, encoding="utf-8")
        self.assert_comandos_saem_com_um(caminho)

    def test_linha_removida_bloqueia_leitura(self):
        caminho = self.preparar()
        linhas = caminho.read_text(encoding="utf-8").splitlines(keepends=True)
        caminho.write_text("".join(linhas[:-1]), encoding="utf-8")
        self.assert_comandos_saem_com_um(caminho)


class TesteColetaSoNaDataDeHoje(BaseDesfechos):
    def setUp(self):
        super().setUp()
        self.definir_agora("2026-12-10T12:00:00Z")
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0), self.membro(CHAVE_C, None, 1.0)])
        recentes = serie({"2026-12-09": 3.0, "2026-12-10": 3.0})
        self.pasta = self.criar_fixtures(
            [
                resposta_fixture(url_serie("tok-a", 1), recentes),
                resposta_fixture(url_serie("bitcoin", 1), serie({"2026-12-09": 100000.0, "2026-12-10": 100000.0})),
                resposta_fixture(url_serie("tok-a", 11), serie({"2026-11-30": 3.0, "2026-12-10": 3.0})),
                resposta_fixture(url_serie("bitcoin", 11), serie({"2026-11-30": 100000.0, "2026-12-10": 100000.0})),
            ]
            + respostas_dex(ENDERECO_C, [par_sintetico(ENDERECO_C, "0x" + "11" * 20, 400.0, 0.2, "v2", "99")])
        )

    def test_data_no_passado_sai_com_dois_sem_gravar(self):
        codigo, saida, erro = executar(["coletar", "--data", "2026-11-30", "--offline", "--fixtures", str(self.pasta)])
        self.assertEqual(codigo, 2, (saida, erro))
        self.assertIn("CRIPTON_AGORA", erro)
        self.assertEqual(self.linhas_desfechos(), [])

    def test_data_no_futuro_sai_com_dois_sem_gravar(self):
        codigo, saida, erro = executar(["coletar", "--data", "2027-03-08", "--offline", "--fixtures", str(self.pasta)])
        self.assertEqual(codigo, 2, (saida, erro))
        self.assertEqual(self.linhas_desfechos(), [])

    def test_funcao_coletar_recusa_data_diferente_de_hoje(self):
        cliente = http_util.Cliente(offline=True, fixtures=self.pasta, hosts_permitidos=desfechos.HOSTS_DESFECHOS)
        with self.assertRaises(ValueError):
            desfechos.coletar(cliente, "2026-11-30")
        self.assertEqual(self.linhas_desfechos(), [])

    def test_coletar_sem_data_mede_hoje(self):
        codigo, saida, erro = executar(["coletar", "--offline", "--fixtures", str(self.pasta)])
        self.assertEqual(codigo, 0, (saida, erro))
        linha_a = self.por_chave(CHAVE_A)
        self.assertEqual(linha_a["estado"], "ok")
        self.assertEqual(linha_a["data_efetiva"], "2026-11-30")
        self.assertTrue(linha_a["evento"])
        linha_c = self.por_chave(CHAVE_C)
        self.assertEqual(linha_c["estado"], "sem_dado")
        self.assertIsNone(linha_c["data_efetiva"])

    def test_data_igual_a_hoje_e_aceita(self):
        codigo, saida, erro = executar(["coletar", "--data", "2026-12-10", "--offline", "--fixtures", str(self.pasta)])
        self.assertEqual(codigo, 0, (saida, erro))

    def test_pendentes_e_resumo_continuam_aceitando_data(self):
        self.assertEqual(executar(["pendentes", "--data", "2026-11-30"])[0], 0)
        self.assertEqual(executar(["resumo", "--data", "2027-03-08"])[0], 0)


class TesteUtConferidoComARun(BaseDesfechos):
    def respostas_boas(self):
        return [
            resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 2.0})),
            resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 100000.0})),
        ]

    def assert_comandos_saem_com_um(self):
        for argumentos in (["pendentes"], ["resumo"], ["coletar", "--offline", "--fixtures", str(self.criar_fixtures(self.respostas_boas()))]):
            codigo, saida, erro = executar(argumentos)
            self.assertEqual(codigo, 1, (argumentos, saida, erro))
            self.assertIn(RUN_ID, erro)
        self.assertEqual(self.linhas_desfechos(), [])

    def test_u_t_apagado_falha_fechado(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        desfechos.caminho_u_t(RUN_ID).unlink()
        with self.assertRaises(ValueError):
            desfechos.pendentes(comum.hoje_utc())
        with self.assertRaises(ValueError):
            desfechos.membros_da_run(RUN_ID)
        self.assert_comandos_saem_com_um()

    def test_u_t_com_preco_adulterado_falha_fechado(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        self.gravar_u_t(RUN_ID, [self.membro(CHAVE_A, "tok-a", 0.25)])
        with self.assertRaises(ValueError):
            desfechos.coletar(self.cliente(self.respostas_boas()), comum.hoje_utc())
        self.assert_comandos_saem_com_um()

    def test_run_sem_registro_do_estagio_universo_falha_fechado(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)], com_universo=False)
        with self.assertRaises(ValueError):
            desfechos.pendentes(comum.hoje_utc())
        with self.assertRaises(ValueError):
            desfechos.membros_da_run(RUN_ID)
        self.assert_comandos_saem_com_um()

    def test_u_t_conferido_expoe_sha_e_registro_original(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        run = desfechos.runs_de_coorte()[0]
        self.assertEqual(len(run["u_t_sha256"]), 64)
        membro = desfechos.membros_da_run(RUN_ID)[0]
        self.assertEqual(membro["preco_usd"], 1.0)
        self.assertEqual(membro["preco_usd_registro"]["observed_at"], OBSERVADO_T0)


class TesteProtocoloDaCoorte(BaseDesfechos):
    def respostas_boas(self):
        return [
            resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 3.0})),
            resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 100000.0})),
        ]

    def test_coorte_com_outro_protocolo_sai_com_um_sem_linhas(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)], protocolo_sha256="f" * 64)
        codigo, saida, erro = executar(["coletar", "--offline", "--fixtures", str(self.criar_fixtures(self.respostas_boas()))])
        self.assertEqual(codigo, 1, (saida, erro))
        self.assertIn(RUN_ID, erro)
        self.assertEqual(self.linhas_desfechos(), [])

    def test_inicio_sem_sha_do_protocolo_sai_com_um(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)], protocolo_sha256="")
        codigo, saida, erro = executar(["coletar", "--offline", "--fixtures", str(self.criar_fixtures(self.respostas_boas()))])
        self.assertEqual(codigo, 1, (saida, erro))
        self.assertEqual(self.linhas_desfechos(), [])

    def test_linha_traz_o_sha_do_protocolo_da_coorte(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        resumo = desfechos.coletar(self.cliente(self.respostas_boas()), comum.hoje_utc())
        self.assertEqual(resumo["gravadas"], 1)
        self.assertEqual(self.por_chave(CHAVE_A)["protocolo_sha256"], SHA_PROTOCOLO_ATUAL)

    def test_protocolo_editado_depois_da_coorte_nao_e_aplicado(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        pasta = Path(tempfile.mkdtemp(prefix="protocolo-", dir=str(self.dados.parent)))
        self.addCleanup(shutil.rmtree, str(pasta), True)
        editado = json.loads(json.dumps(PROTOCOLO_ATUAL))
        editado["desfechos"]["evento_retorno_min_vs_btc"] = 2.5
        editado["desfechos"]["custo_fixo_pct"] = 10.0
        copia = pasta / modulo_protocolo.CAMINHO_PADRAO.name
        copia.write_text(json.dumps(editado), encoding="utf-8")
        with mock.patch.object(modulo_protocolo, "CAMINHO_PADRAO", copia):
            resumo = desfechos.coletar(self.cliente(self.respostas_boas()), comum.hoje_utc())
            codigo, saida, erro = executar(["coletar", "--offline", "--fixtures", str(self.criar_fixtures(self.respostas_boas()))])
        self.assertEqual(resumo["gravadas"], 0, resumo)
        self.assertIn(RUN_ID, resumo["coortes_bloqueadas"])
        self.assertEqual(codigo, 1, (saida, erro))
        self.assertEqual(self.linhas_desfechos(), [])

    def test_protocolo_injetado_com_sha_divergente_bloqueia(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        resumo = desfechos.coletar(self.cliente(self.respostas_boas()), comum.hoje_utc(), protocolo=PROTOCOLO_ATUAL, protocolo_sha256="0" * 64)
        self.assertIn(RUN_ID, resumo["coortes_bloqueadas"])
        self.assertEqual(self.linhas_desfechos(), [])

    def test_protocolo_injetado_com_sha_da_coorte_e_aceito(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        resumo = desfechos.coletar(self.cliente(self.respostas_boas()), comum.hoje_utc(), protocolo=PROTOCOLO_ATUAL, protocolo_sha256=SHA_PROTOCOLO_ATUAL)
        self.assertEqual(resumo["coortes_bloqueadas"], {})
        self.assertEqual(self.por_chave(CHAVE_A)["protocolo_sha256"], SHA_PROTOCOLO_ATUAL)


    def test_protocolo_injetado_sem_sha_bloqueia_sem_gravar(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        resumo = desfechos.coletar(self.cliente(self.respostas_boas()), comum.hoje_utc(), protocolo=PROTOCOLO_ATUAL)
        self.assertIn(RUN_ID, resumo["coortes_bloqueadas"])
        self.assertIn("sem protocolo_sha256", resumo["coortes_bloqueadas"][RUN_ID])
        self.assertEqual(self.linhas_desfechos(), [])

    def test_limite_nao_e_gasto_por_coorte_bloqueada(self):
        outra_run = "20260901T120000Z-abcd1234"
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)], protocolo_sha256="f" * 64)
        self.gravar_run(run_id=outra_run, as_of="2026-09-01T12:00:00Z", membros=[self.membro(CHAVE_B, "tok-b", 1.0)])
        respostas = [
            resposta_fixture(url_serie("tok-b", 7), serie({"2026-12-01": 3.0})),
            resposta_fixture(url_serie("bitcoin", 7), serie({"2026-12-01": 100000.0})),
        ]
        for _rodada in range(2):
            resumo = desfechos.coletar(self.cliente(respostas), comum.hoje_utc(), limite=1)
            self.assertIn(RUN_ID, resumo["coortes_bloqueadas"])
        self.assertEqual([(linha["run_id"], linha["asset_key"]) for linha in self.linhas_desfechos()], [(outra_run, CHAVE_B)])


class TesteCadeiaComJsonQueNaoEObjeto(BaseDesfechos):
    def test_resumo_e_pendentes_recusam_cadeia_com_linha_que_nao_e_objeto(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        for linha in ("null\n", "[1]\n", "[]\n"):
            with self.subTest(linha=linha):
                desfechos.caminho_desfechos().write_text(linha, encoding="utf-8")
                for comando in ("resumo", "pendentes"):
                    codigo, saida, erro = executar([comando])
                    self.assertEqual(codigo, 1, (comando, saida, erro))
                    self.assertIn("cadeia corrompida", erro)
                    self.assertNotIn("Traceback", erro)
                    self.assertNotIn(RUN_ID, saida)


class TesteObservacaoDoT0(BaseDesfechos):
    def test_linha_ok_preserva_a_observacao_original_do_t0(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        cliente = self.cliente(
            [
                resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 2.0})),
                resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 100000.0})),
            ]
        )
        desfechos.coletar(cliente, comum.hoje_utc())
        linha = self.por_chave(CHAVE_A)
        self.assertEqual(linha["estado"], "ok")
        for campo in ("preco_t0", "btc_t0"):
            self.assertEqual(linha[campo]["observed_at"], OBSERVADO_T0)
            self.assertEqual(linha[campo]["source_url"], URL_MARKETS)
        self.assertEqual(linha["preco_t0"]["artefato"], "u_t/" + RUN_ID)
        self.assertEqual(linha["btc_t0"]["artefato"], "execucoes.jsonl:" + RUN_ID)

    def test_linha_sem_dado_com_t0_preserva_a_observacao_original(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        cliente = self.cliente(
            [
                resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 2.0})),
                resposta_fixture(url_serie("bitcoin", 8), serie({"2026-12-06": 100000.0})),
            ]
        )
        desfechos.coletar(cliente, comum.hoje_utc())
        linha = self.por_chave(CHAVE_A)
        self.assertEqual(linha["estado"], "sem_dado")
        for campo in ("preco_t0", "btc_t0"):
            self.assertEqual(linha[campo]["observed_at"], OBSERVADO_T0)
            self.assertEqual(linha[campo]["source_url"], URL_MARKETS)

    def test_t0_sem_observed_at_usa_o_as_of_da_coorte_e_nunca_a_data_alvo(self):
        membro = {"asset_key": CHAVE_A, "gecko_id": "tok-a", "preco_usd": 1.0}
        self.gravar_run(as_of="2026-08-31T09:30:00Z", membros=[membro], btc=100000.0, btc_como_valor=False)
        cliente = self.cliente(
            [
                resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 2.0})),
                resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 100000.0})),
            ]
        )
        desfechos.coletar(cliente, comum.hoje_utc())
        linha = self.por_chave(CHAVE_A)
        self.assertEqual(linha["estado"], "ok")
        self.assertEqual(linha["preco_t0"]["observed_at"], "2026-08-31T09:30:00Z")
        self.assertEqual(linha["preco_t0"]["source_url"], "u_t/" + RUN_ID)
        self.assertEqual(linha["btc_t0"]["observed_at"], "2026-08-31T09:30:00Z")
        self.assertEqual(linha["btc_t0"]["source_url"], "execucoes.jsonl:" + RUN_ID)


class TesteMorteComTodosOsPares(BaseDesfechos):
    def setUp(self):
        super().setUp()
        self.definir_agora("2026-12-01T12:00:00Z")

    def test_par_principal_pequeno_nao_decide_morte(self):
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])
        pequeno = par_sintetico(ENDERECO_C, "0x" + "11" * 20, 960.0, 0.48, "v2", "99")
        grande = par_sintetico(ENDERECO_C, "0x" + "12" * 20, 50000.0, 25.0, "v3", "98")
        cliente = self.cliente(
            [
                resposta_fixture(url_tokens_v1("ethereum", ENDERECO_C), [pequeno]),
                resposta_fixture(url_dex("ethereum", ENDERECO_C), [pequeno, grande]),
                resposta_fixture(url_serie("bitcoin", 2), serie({"2026-11-30": 100000.0, "2026-12-01": 100000.0})),
            ]
        )
        desfechos.coletar(cliente, comum.hoje_utc())
        linha = self.por_chave(CHAVE_C)
        self.assertEqual(linha["estado"], "ok", linha)
        self.assertEqual(linha["fonte"], "dexscreener")
        self.assertEqual(linha["preco_t"]["source_url"], url_dex("ethereum", ENDERECO_C))
        self.assertAlmostEqual(linha["retorno_bruto_vs_btc"]["valor"], 1.0, places=9)

    def test_token_so_como_cotacao_vira_sem_dado(self):
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 1.0)])
        so_cotacao = [par_sintetico(ENDERECO_OUTRO, ENDERECO_C, 50000.0, 25.0, None, "97")]
        desfechos.coletar(self.cliente(respostas_dex(ENDERECO_C, so_cotacao)), comum.hoje_utc())
        linha = self.por_chave(CHAVE_C)
        self.assertEqual(linha["estado"], "sem_dado")
        self.assertIn("fonte_dexscreener", linha["rotulos"])
        self.assertNotIn("morto", linha["rotulos"])
        self.assertIsNone(linha["evento"])
        self.assertIn("cotação", linha["motivo"])


class TesteMorteNaoConfirmadaComParesForaDaSoma(BaseDesfechos):
    def setUp(self):
        super().setUp()
        self.definir_agora("2026-12-01T12:00:00Z")

    def coletar_pares(self, pares: list) -> dict:
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])
        cliente = self.cliente(
            [
                resposta_fixture(url_dex("ethereum", ENDERECO_C), pares),
                resposta_fixture(url_serie("bitcoin", 2), serie({"2026-11-30": 100000.0, "2026-12-01": 100000.0})),
            ]
        )
        resumo = desfechos.coletar(cliente, comum.hoje_utc())
        self.assertEqual(resumo["gravadas"], 1, resumo)
        return self.por_chave(CHAVE_C)

    def par_pequeno(self) -> dict:
        return par_sintetico(ENDERECO_C, "0x" + "11" * 20, 300.0, 0.15, "v3", "99")

    def assert_morte_nao_confirmada(self, linha: dict):
        self.assertEqual(linha["estado"], "sem_dado", linha)
        self.assertIn("fonte_dexscreener", linha["rotulos"])
        self.assertNotIn("morto", linha["rotulos"])
        self.assertIsNone(linha["evento"])
        self.assertIn("morte não confirmada", linha["motivo"])
        self.assertEqual(linha["retorno_liquido_vs_btc"]["estado"], "sem_dado")
        self.assertIsNone(linha["retorno_liquido_vs_btc"]["valor"])
        self.assertEqual(linha["retorno_bruto_vs_btc"]["estado"], "sem_dado")
        self.assertIsNone(linha["retorno_bruto_vs_btc"]["valor"])

    def test_par_v2_inflado_fora_da_soma_impede_morte(self):
        inflado = par_sintetico(ENDERECO_C, "0x" + "13" * 20, 2_000_000.0, 25.0, "v2", "98")
        linha = self.coletar_pares([inflado, self.par_pequeno()])
        self.assert_morte_nao_confirmada(linha)
        self.assertIn("inflados: 1", linha["motivo"])

    def test_par_sem_liquidez_recalculavel_fora_da_soma_impede_morte(self):
        sem_cotacao = par_sintetico(ENDERECO_C, "0x" + "14" * 20, 2_000_000.0, 25.0, None, "97")
        sem_cotacao["liquidity"] = {"usd": 2_000_000.0}
        linha = self.coletar_pares([sem_cotacao, self.par_pequeno()])
        self.assert_morte_nao_confirmada(linha)
        self.assertIn("sem liquidez confiável: 1", linha["motivo"])

    def test_so_pares_contabilizados_abaixo_do_limite_continua_morto(self):
        outro_pequeno = par_sintetico(ENDERECO_C, "0x" + "15" * 20, 200.0, 0.1, "v2", "96")
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])
        for instante in ("2026-12-01T12:00:00Z", "2026-12-02T12:00:00Z"):
            self.definir_agora(instante)
            cliente = self.cliente([resposta_fixture(url_dex("ethereum", ENDERECO_C), [self.par_pequeno(), outro_pequeno])])
            resumo = desfechos.coletar(cliente, comum.hoje_utc())
        self.assertEqual(resumo["gravadas"], 1, resumo)
        linha = self.por_chave(CHAVE_C)
        self.assertEqual(linha["estado"], "morto", linha)
        self.assertEqual(linha["retorno_liquido_vs_btc"]["valor"], -1.0)

    def test_par_fora_da_soma_com_soma_acima_do_limite_segue_com_preco(self):
        inflado = par_sintetico(ENDERECO_C, "0x" + "13" * 20, 2_000_000.0, 25.0, "v2", "98")
        grande = par_sintetico(ENDERECO_C, "0x" + "12" * 20, 50000.0, 25.0, "v3", "95")
        linha = self.coletar_pares([inflado, grande])
        self.assertEqual(linha["estado"], "ok", linha)
        self.assertAlmostEqual(linha["retorno_bruto_vs_btc"]["valor"], 1.0, places=9)
