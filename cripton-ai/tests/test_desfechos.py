from __future__ import annotations

import calendar
import gzip
import io
import json
import shutil
import tempfile
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from unittest import mock

from apoio import CasoComDados, fixture, resposta_fixture

import cadeia
import comum
import desfechos
import http_util
import linguagem
import protocolo as modulo_protocolo

RUN_ID = "20260831T120000Z-abcd1234"
ENDERECO_A = "0x" + "a1" * 20
ENDERECO_B = "0x" + "b2" * 20
ENDERECO_C = "0x" + "c3" * 20
ENDERECO_D = "0x" + "d4" * 20
ENDERECO_E = "0x" + "e5" * 20
CHAVE_A = "ethereum:" + ENDERECO_A
CHAVE_B = "ethereum:" + ENDERECO_B
CHAVE_C = "ethereum:" + ENDERECO_C
CHAVE_D = "ethereum:" + ENDERECO_D
CHAVE_E = "base:" + ENDERECO_E
PROTOCOLO_ATUAL, SHA_PROTOCOLO_ATUAL = modulo_protocolo.carregar()
VERSAO_PROTOCOLO = PROTOCOLO_ATUAL["versao"]


def milissegundos(dia: str) -> int:
    ano, mes, dia_do_mes = (int(parte) for parte in dia.split("-"))
    return calendar.timegm((ano, mes, dia_do_mes, 0, 0, 0)) * 1000


def url_serie(gecko_id: str, dias: int) -> str:
    return f"https://api.coingecko.com/api/v3/coins/{gecko_id}/market_chart?vs_currency=usd&days={dias}&interval=daily"


def url_dex(chain: str, endereco: str) -> str:
    return f"https://api.dexscreener.com/token-pairs/v1/{chain}/{endereco}"


def serie(pontos: dict) -> dict:
    return {"prices": [[milissegundos(dia), preco] for dia, preco in sorted(pontos.items())]}


def par_dex(chain: str, endereco: str, liquidez_usd: float, liquidez_cotacao: float) -> dict:
    return {
        "chainId": chain,
        "dexId": "uniswap",
        "labels": ["v2"],
        "pairAddress": "0x" + "99" * 20,
        "baseToken": {"address": endereco, "symbol": "SINT", "name": "Sintetico"},
        "quoteToken": {"address": "0x" + "11" * 20, "symbol": "WETH"},
        "priceUsd": "0.001",
        "priceNative": "0.000001",
        "liquidity": {"usd": liquidez_usd, "base": 1000.0, "quote": liquidez_cotacao},
        "txns": {"h24": {"buys": 12, "sells": 11}, "h1": {"buys": 1, "sells": 1}},
        "volume": {"h24": 1000.0},
        "priceChange": {"h1": 0.1, "h24": 1.0},
        "pairCreatedAt": 1700000000000,
    }


class BaseDesfechos(CasoComDados):
    def gravar_run(
        self,
        run_id=RUN_ID,
        as_of="2026-08-31T12:00:00Z",
        coorte=True,
        concluida=True,
        falhou=False,
        btc=100000.0,
        membros=None,
        btc_como_valor=True,
        com_universo=True,
        protocolo_sha256=SHA_PROTOCOLO_ATUAL,
        protocolo_versao=VERSAO_PROTOCOLO,
    ):
        caminho = desfechos.caminho_execucoes()
        cadeia.acrescentar(
            caminho,
            {"tipo": "inicio", "run_id": run_id, "as_of_utc": as_of, "coorte": coorte, "protocolo_versao": protocolo_versao, "protocolo_sha256": protocolo_sha256},
        )
        cadeia.acrescentar(
            caminho,
            {
                "tipo": "estagio",
                "estagio": "coletar",
                "run_id": run_id,
                "btc_usd": comum.valor(btc, "https://api.coingecko.com/api/v3/coins/markets", as_of) if btc_como_valor else btc,
            },
        )
        if membros is not None:
            sha_u_t = self.gravar_u_t(run_id, membros)
            if com_universo:
                cadeia.acrescentar(
                    caminho,
                    {"tipo": "estagio", "estagio": "universo", "run_id": run_id, "protocolo_sha256": protocolo_sha256, "u_t_sha256": sha_u_t, "n_membros": len(membros)},
                )
        if concluida:
            registro = {"tipo": "fim", "run_id": run_id, "exibidos": 0}
            if falhou:
                registro["falhou"] = True
            cadeia.acrescentar(caminho, registro)

    def gravar_u_t(self, run_id, membros):
        conteudo = "".join(comum.json_canonico(membro) + "\n" for membro in sorted(membros, key=lambda item: item["asset_key"])).encode("utf-8")
        with gzip.open(comum.caminho_dados("descoberta", "u_t", run_id + ".jsonl.gz"), "wb") as saida:
            saida.write(conteudo)
        return comum.sha256_bytes(conteudo)

    def membro(self, chave, gecko_id, preco):
        return {"asset_key": chave, "gecko_id": gecko_id, "preco_usd": comum.valor(preco, "https://api.coingecko.com/api/v3/coins/markets", "2026-08-31T12:00:00Z")}

    def linhas_desfechos(self):
        return cadeia.ler(desfechos.caminho_desfechos())

    def cliente(self, respostas):
        pasta = self.criar_fixtures(respostas)
        return http_util.Cliente(offline=True, fixtures=pasta, hosts_permitidos=desfechos.HOSTS_DESFECHOS)

    def por_chave(self, chave, horizonte=3):
        encontradas = [linha for linha in self.linhas_desfechos() if linha["asset_key"] == chave and linha["horizonte_meses"] == horizonte]
        self.assertEqual(len(encontradas), 1, encontradas)
        return encontradas[0]


class TesteDatasAlvo(BaseDesfechos):
    def test_mes_sem_o_dia_usa_o_ultimo_dia_do_mes(self):
        self.assertEqual(desfechos.somar_meses(date(2026, 8, 31), 3), date(2026, 11, 30))
        self.assertEqual(desfechos.somar_meses(date(2026, 11, 30), 3), date(2027, 2, 28))
        self.assertEqual(desfechos.somar_meses(date(2027, 11, 30), 3), date(2028, 2, 29))
        self.assertEqual(desfechos.somar_meses(date(2026, 8, 31), 12), date(2027, 8, 31))
        self.assertEqual(desfechos.somar_meses(date(2026, 12, 15), 3), date(2027, 3, 15))

    def test_pendentes_cobrem_os_tres_horizontes_de_todos_os_membros(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0), self.membro(CHAVE_B, None, 2.0)])
        lista = desfechos.pendentes("2026-12-07")
        self.assertEqual(len(lista), 6)
        alvos = {(item["horizonte_meses"], item["data_alvo"]) for item in lista}
        self.assertEqual(alvos, {(3, "2026-11-30"), (6, "2027-02-28"), (12, "2027-08-31")})
        self.assertEqual({item["gecko_id"] for item in lista}, {"tok-a", None})
        self.assertEqual({item["run_id"] for item in lista}, {RUN_ID})

    def test_so_runs_de_coorte_concluidas_sem_falha_entram(self):
        membros = [self.membro(CHAVE_A, "tok-a", 1.0)]
        self.gravar_run(run_id="20260101T000000Z-aaaaaaaa", as_of="2026-01-01T00:00:00Z", coorte=False, membros=membros)
        self.gravar_run(run_id="20260201T000000Z-aaaaaaaa", as_of="2026-02-01T00:00:00Z", falhou=True, membros=membros)
        self.gravar_run(run_id="20260301T000000Z-aaaaaaaa", as_of="2026-03-01T00:00:00Z", concluida=False, membros=membros)
        self.gravar_run(run_id="20260401T000000Z-aaaaaaaa", as_of="2026-04-01T00:00:00Z", membros=membros)
        runs = {item["run_id"] for item in desfechos.pendentes("2026-12-07")}
        self.assertEqual(runs, {"20260401T000000Z-aaaaaaaa"})

    def test_execucoes_adulterada_falha_fechado(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        caminho = desfechos.caminho_execucoes()
        caminho.write_text(caminho.read_text(encoding="utf-8").replace("exibidos", "exibidoz"), encoding="utf-8")
        with self.assertRaises(ValueError):
            desfechos.pendentes("2026-12-07")


class TesteColeta(BaseDesfechos):
    def test_retorno_contra_btc_liquido_de_custos_e_evento(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0), self.membro(CHAVE_D, "tok-d", 1.0)])
        cliente = self.cliente(
            [
                resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 3.0, "2026-12-01": 3.5})),
                resposta_fixture(url_serie("tok-d", 8), serie({"2026-11-30": 5.0})),
                resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 200000.0})),
            ]
        )
        resumo = desfechos.coletar(cliente, "2026-12-07")
        self.assertEqual(resumo["gravadas"], 2)
        self.assertFalse(resumo["parcial"])
        linha_a = self.por_chave(CHAVE_A)
        self.assertEqual(linha_a["estado"], "ok")
        self.assertAlmostEqual(linha_a["retorno_bruto_vs_btc"]["valor"], 0.5, places=9)
        self.assertAlmostEqual(linha_a["retorno_liquido_vs_btc"]["valor"], 1.5 * 0.98 - 1.0, places=9)
        self.assertFalse(linha_a["evento"])
        linha_d = self.por_chave(CHAVE_D)
        self.assertAlmostEqual(linha_d["retorno_liquido_vs_btc"]["valor"], 2.5 * 0.98 - 1.0, places=9)
        self.assertTrue(linha_d["evento"])
        for campo in ("preco_t", "retorno_liquido_vs_btc", "retorno_bruto_vs_btc", "btc_t"):
            self.assertTrue(linha_a[campo]["source_url"])
            self.assertTrue(linha_a[campo]["observed_at"])
        self.assertEqual(linha_a["custos"]["origem"], "protocolo.custo_fixo_pct")
        self.assertEqual(linha_a["custos"]["pct_ida_e_volta"], 2.0)

    def test_custos_do_investidor_quando_existem(self):
        comum.gravar_json(comum.caminho_dados("config", "investidor.json"), {"ordem_referencia_usd": 100.0, "limite_perda_pct": 10, "custos": {"taxa_negociacao_pct": 0.3, "spread_pct": 0.2}})
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        cliente = self.cliente(
            [
                resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 2.0})),
                resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 100000.0})),
            ]
        )
        desfechos.coletar(cliente, "2026-12-07")
        linha = self.por_chave(CHAVE_A)
        self.assertEqual(linha["custos"]["origem"], "investidor.json")
        self.assertAlmostEqual(linha["custos"]["pct_ida_e_volta"], 1.0)
        self.assertAlmostEqual(linha["retorno_liquido_vs_btc"]["valor"], 2.0 * 0.99 - 1.0, places=9)

    def test_data_efetiva_dentro_da_tolerancia_e_registrada_junto_da_pedida(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0), self.membro(CHAVE_B, "tok-b", 1.0)])
        cliente = self.cliente(
            [
                resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 2.0})),
                resposta_fixture(url_serie("tok-b", 8), serie({"2026-12-02": 2.0, "2026-12-05": 9.0})),
                resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 100000.0})),
            ]
        )
        desfechos.coletar(cliente, "2026-12-07")
        exata = self.por_chave(CHAVE_A)
        self.assertEqual((exata["data_pedida"], exata["data_efetiva"]), ("2026-11-30", "2026-11-30"))
        vizinha = self.por_chave(CHAVE_B)
        self.assertEqual(vizinha["data_pedida"], "2026-11-30")
        self.assertEqual(vizinha["data_efetiva"], "2026-12-02")
        self.assertEqual(vizinha["estado"], "ok")
        self.assertEqual(vizinha["preco_t"]["valor"], 2.0)

    def test_ponto_fora_da_tolerancia_nao_e_usado(self):
        self.gravar_run(membros=[self.membro(CHAVE_B, "tok-b", 1.0)])
        cliente = self.cliente(
            [
                resposta_fixture(url_serie("tok-b", 8), serie({"2026-12-04": 9.0})),
                resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 100000.0})),
            ]
        )
        desfechos.coletar(cliente, "2026-12-07")
        linha = self.por_chave(CHAVE_B)
        self.assertEqual(linha["estado"], "sem_dado")
        self.assertIsNone(linha["preco_t"]["valor"])

    def test_token_morto_vira_menos_cem_por_cento_sem_par(self):
        self.definir_agora("2026-12-01T12:00:00Z")
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 1.0)])
        cliente = self.cliente([resposta_fixture(url_dex("ethereum", ENDERECO_C), [])])
        resumo = desfechos.coletar(cliente, "2026-12-01")
        self.assertEqual((resumo["morto"], resumo["provisorias"]), (0, 1), resumo)
        self.assertEqual(self.linhas_desfechos(), [])
        self.definir_agora("2026-12-02T12:00:00Z")
        cliente = self.cliente([resposta_fixture(url_dex("ethereum", ENDERECO_C), [])])
        resumo = desfechos.coletar(cliente, "2026-12-02")
        self.assertEqual(resumo["morto"], 1)
        linha = self.por_chave(CHAVE_C)
        self.assertEqual(linha["estado"], "morto")
        self.assertEqual(linha["retorno_liquido_vs_btc"]["valor"], -1.0)
        self.assertEqual(linha["retorno_bruto_vs_btc"]["valor"], -1.0)
        self.assertIn("morto", linha["rotulos"])
        self.assertIn("fonte_dexscreener", linha["rotulos"])
        self.assertFalse(linha["evento"])
        self.assertTrue(linha["retorno_liquido_vs_btc"]["source_url"])

    def test_token_morto_por_liquidez_abaixo_do_limite(self):
        self.definir_agora("2026-12-01T12:00:00Z")
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 1.0)])
        for instante, dia in (("2026-12-01T12:00:00Z", "2026-12-01"), ("2026-12-02T12:00:00Z", "2026-12-02")):
            self.definir_agora(instante)
            cliente = self.cliente([resposta_fixture(url_dex("ethereum", ENDERECO_C), [par_dex("ethereum", ENDERECO_C, 400.0, 0.2)])])
            desfechos.coletar(cliente, dia)
        linha = self.por_chave(CHAVE_C)
        self.assertEqual(linha["estado"], "morto")
        self.assertEqual(linha["retorno_liquido_vs_btc"]["valor"], -1.0)

    def test_token_fora_do_coingecko_com_liquidez_usa_dexscreener_rotulado(self):
        self.definir_agora("2026-12-01T12:00:00Z")
        self.gravar_run(membros=[self.membro(CHAVE_E, None, 0.0005)])
        cliente = self.cliente(
            [
                resposta_fixture(url_dex("base", ENDERECO_E), [par_dex("base", ENDERECO_E, 50000.0, 25.0)]),
                resposta_fixture(url_serie("bitcoin", 2), serie({"2026-11-30": 100000.0, "2026-12-01": 100000.0})),
            ]
        )
        desfechos.coletar(cliente, "2026-12-01")
        linha = self.por_chave(CHAVE_E)
        self.assertEqual(linha["estado"], "ok")
        self.assertEqual(linha["fonte"], "dexscreener")
        self.assertIn("fonte_dexscreener", linha["rotulos"])
        self.assertAlmostEqual(linha["retorno_bruto_vs_btc"]["valor"], 1.0, places=9)
        self.assertEqual(linha["data_pedida"], "2026-11-30")
        self.assertEqual(linha["data_efetiva"], "2026-12-01")

    def test_sem_dado_nunca_vira_zero(self):
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 1.0), self.membro(CHAVE_A, "tok-a", None)])
        cliente = self.cliente(
            [
                resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 2.0})),
                resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 100000.0})),
            ]
        )
        desfechos.coletar(cliente, "2026-12-07")
        fora_da_tolerancia = self.por_chave(CHAVE_C)
        sem_preco_inicial = self.por_chave(CHAVE_A)
        for linha in (fora_da_tolerancia, sem_preco_inicial):
            self.assertEqual(linha["estado"], "sem_dado")
            self.assertIsNone(linha["evento"])
            for campo in ("retorno_bruto_vs_btc", "retorno_liquido_vs_btc"):
                self.assertTrue(comum.eh_sem_dado(linha[campo]))
                self.assertIsNone(linha[campo]["valor"])
            self.assertTrue(linha["motivo"])
        self.assertIsNone(sem_preco_inicial["preco_t0"]["valor"])
        self.assertEqual(sem_preco_inicial["preco_t"]["valor"], 2.0)

    def test_btc_inicial_ausente_gera_sem_dado_e_nao_zero(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)], btc=None, btc_como_valor=False)
        cliente = self.cliente(
            [
                resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 2.0})),
                resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 100000.0})),
            ]
        )
        desfechos.coletar(cliente, "2026-12-07")
        linha = self.por_chave(CHAVE_A)
        self.assertEqual(linha["estado"], "sem_dado")
        self.assertTrue(comum.eh_sem_dado(linha["retorno_liquido_vs_btc"]))

    def test_nao_duplica_linhas_em_nova_coleta(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        respostas = [
            resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 2.0})),
            resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 100000.0})),
        ]
        primeira = desfechos.coletar(self.cliente(respostas), "2026-12-07")
        self.assertEqual(primeira["gravadas"], 1)
        antes = self.linhas_desfechos()
        segundo = desfechos.coletar(self.cliente([]), "2026-12-07")
        self.assertEqual(segundo["gravadas"], 0)
        self.assertEqual(segundo["devidos"], 0)
        self.assertEqual(self.linhas_desfechos(), antes)
        self.assertEqual(len([item for item in desfechos.pendentes("2026-12-07") if item["horizonte_meses"] == 3]), 0)
        valido, erros = cadeia.verificar(desfechos.caminho_desfechos())
        self.assertTrue(valido, erros)

    def test_so_coleta_o_que_ja_venceu(self):
        self.definir_agora("2026-11-29T12:00:00Z")
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        resumo = desfechos.coletar(self.cliente([]), "2026-11-29")
        self.assertEqual(resumo["devidos"], 0)
        self.assertEqual(resumo["gravadas"], 0)
        self.assertEqual(len(desfechos.pendentes("2026-11-29")), 3)

    def test_limite_restringe_e_marca_parcial(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0), self.membro(CHAVE_B, "tok-b", 1.0)])
        cliente = self.cliente(
            [
                resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 2.0})),
                resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 100000.0})),
            ]
        )
        resumo = desfechos.coletar(cliente, "2026-12-07", limite=1)
        self.assertEqual(resumo["gravadas"], 1)
        self.assertTrue(resumo["parcial"])
        self.assertEqual(len(self.linhas_desfechos()), 1)

    def test_host_parado_deixa_pendente_sem_gravar_zero(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        limite = {"status": 429, "dados": {"status": {"error_code": 429}}}
        cliente = self.cliente([{"metodo": "GET", "url": url_serie("tok-a", 8), "corpo": None, "sequencia": [limite, limite]}])
        resumo = desfechos.coletar(cliente, "2026-12-07")
        self.assertTrue(resumo["parcial"])
        self.assertTrue(resumo["host_parado"])
        self.assertEqual(resumo["gravadas"], 0)
        self.assertEqual(self.linhas_desfechos(), [])
        self.assertEqual(len([item for item in desfechos.pendentes("2026-12-07") if item["horizonte_meses"] == 3]), 1)

    def test_falha_de_rede_deixa_pendente(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        resumo = desfechos.coletar(self.cliente([]), "2026-12-07")
        self.assertEqual(resumo["adiadas"], 1)
        self.assertTrue(resumo["parcial"])
        self.assertEqual(self.linhas_desfechos(), [])

    def test_hosts_usados_ficam_na_allowlist_do_modulo(self):
        self.definir_agora("2026-12-01T12:00:00Z")
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0), self.membro(CHAVE_C, None, 1.0)])
        cliente = self.cliente(
            [
                resposta_fixture(url_serie("tok-a", 2), serie({"2026-11-30": 2.0})),
                resposta_fixture(url_serie("bitcoin", 2), serie({"2026-11-30": 100000.0})),
                resposta_fixture(url_dex("ethereum", ENDERECO_C), []),
            ]
        )
        desfechos.coletar(cliente, "2026-12-01")
        self.assertTrue(set(cliente.hosts_usados()) <= set(desfechos.HOSTS_DESFECHOS))
        self.definir_agora("2026-12-02T12:00:00Z")
        cliente = self.cliente([resposta_fixture(url_dex("ethereum", ENDERECO_C), [])])
        desfechos.coletar(cliente, "2026-12-02")
        self.assertTrue(set(cliente.hosts_usados()) <= set(desfechos.HOSTS_DESFECHOS))
        self.assertEqual(self.por_chave(CHAVE_C)["estado"], "morto")


class TesteResumoECLI(BaseDesfechos):
    def test_resumo_sem_poder_e_sem_afirmar_eficacia(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        cliente = self.cliente(
            [
                resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 9.0})),
                resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 100000.0})),
            ]
        )
        desfechos.coletar(cliente, "2026-12-07")
        resumo = desfechos.resumir("2026-12-07")
        self.assertTrue(resumo["sem_poder"])
        self.assertIsNone(resumo["n_poder"])
        texto = desfechos.texto_do_resumo(resumo)
        self.assertIn("evidência insuficiente", texto)
        self.assertIn("sem poder", texto)
        self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])
        self.assertEqual(resumo["por_coorte"][RUN_ID]["3"]["linhas"], 1)
        self.assertEqual(resumo["por_coorte"][RUN_ID]["3"]["eventos"], 1)

    def test_resumo_com_n_abaixo_de_n_poder_continua_insuficiente(self):
        self.gravar_run(membros=[])
        protocolo = json.loads(json.dumps(PROTOCOLO_ATUAL))
        protocolo["avaliacao"]["n_poder"] = 320
        resumo = desfechos.resumir("2026-12-07", protocolo)
        self.assertTrue(resumo["sem_poder"])
        self.assertIn("evidência insuficiente", desfechos.texto_do_resumo(resumo))

    def test_resumo_sem_dados_ainda_diz_evidencia_insuficiente(self):
        texto = desfechos.texto_do_resumo(desfechos.resumir("2026-12-07"))
        self.assertIn("evidência insuficiente", texto)

    def test_cli_help_sai_com_zero(self):
        saida = io.StringIO()
        with redirect_stdout(saida):
            with self.assertRaises(SystemExit) as contexto:
                desfechos.main(["--help"])
        self.assertEqual(contexto.exception.code, 0)
        for comando in ("pendentes", "coletar", "resumo"):
            self.assertIn(comando, saida.getvalue())

    def test_cli_pendentes_e_resumo(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        saida = io.StringIO()
        with redirect_stdout(saida):
            codigo = desfechos.main(["pendentes", "--data", "2026-12-07"])
        self.assertEqual(codigo, 0)
        self.assertIn("devidos", saida.getvalue())
        saida = io.StringIO()
        with redirect_stdout(saida):
            codigo = desfechos.main(["resumo", "--data", "2026-12-07"])
        self.assertEqual(codigo, 0)
        self.assertIn("evidência insuficiente", saida.getvalue())

    def test_cli_data_invalida_sai_com_dois(self):
        self.assertEqual(desfechos.main(["pendentes", "--data", "ontem"]), 2)

    def test_cli_coletar_offline_com_fixture_em_arquivo(self):
        self.definir_agora("2026-12-02T12:00:00Z")
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        pasta = self.criar_fixtures(
            [
                resposta_fixture(url_serie("tok-a", 3), arquivo="serie.json"),
                resposta_fixture(url_serie("bitcoin", 3), serie({"2026-11-30": 100000.0, "2026-12-01": 100000.0, "2026-12-02": 100000.0})),
            ]
        )
        shutil.copy(str(fixture("desfechos", "serie_sintetica.json")), str(Path(pasta) / "serie.json"))
        saida = io.StringIO()
        with redirect_stdout(saida):
            codigo = desfechos.main(["coletar", "--offline", "--fixtures", str(pasta)])
        self.assertEqual(codigo, 0, saida.getvalue())
        linha = self.por_chave(CHAVE_A)
        self.assertEqual(linha["estado"], "ok")
        self.assertEqual(linha["data_efetiva"], "2026-11-30")
        self.assertEqual(linha["preco_t"]["valor"], 2.0)

    def test_cli_coletar_parcial_sai_com_tres(self):
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        pasta = self.criar_fixtures([])
        saida = io.StringIO()
        with redirect_stdout(saida):
            codigo = desfechos.main(["coletar", "--offline", "--fixtures", str(pasta)])
        self.assertEqual(codigo, 3)
        self.assertIn("rode de novo", saida.getvalue())

    def test_cli_nao_escreve_fora_de_data(self):
        exclusiva = self.isolar_dados_em_pasta_exclusiva()
        self.gravar_run(membros=[self.membro(CHAVE_A, "tok-a", 1.0)])
        antes = set(exclusiva.iterdir())
        with mock.patch.object(tempfile, "tempdir", str(exclusiva)):
            desfechos.main(["pendentes", "--data", "2026-12-07"])
        depois = set(exclusiva.iterdir())
        self.assertEqual(antes, depois)
