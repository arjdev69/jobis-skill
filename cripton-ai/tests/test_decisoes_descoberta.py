from __future__ import annotations

import contextlib
import io
import json
import os
import plistlib
import subprocess
import sys
import types
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest import mock

from apoio import AGORA_PADRAO, PASTA_SCRIPTS, CasoComDados, resposta_fixture

import agendamento
import cadeia
import comum
import descobrir
import desfechos
import http_util
import linguagem
import mercado
import protocolo as modulo_protocolo
import reconfirmar
from test_descobrir import BaseDescoberta, CenarioFalso, Relogio, tokens_padrao
from test_desfechos import (
    CHAVE_A,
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

WETH_ARBITRUM = "0x82af49447d8a07e3bd95bd0d56f35241523fbab1"
ENDERECO_RECONF = "0x" + "5a" * 20
URL_RECONF = f"https://api.dexscreener.com/token-pairs/v1/arbitrum/{ENDERECO_RECONF}"
COTACAO_C = "0x" + "11" * 20
REFERENCIA = PASTA_SCRIPTS.parent / "references" / "descoberta.md"


def copia_do_protocolo() -> Dict[str, Any]:
    return json.loads(json.dumps(PROTOCOLO_ATUAL))


def saida_de(funcao: Any, *argumentos: Any, **opcoes: Any):
    saida, erro = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro):
        codigo = funcao(*argumentos, **opcoes)
    return codigo, saida.getvalue(), erro.getvalue()


def par_reconfirmacao(h1: Optional[float], transacoes_h1: Optional[Dict[str, Any]], liquidez_cotacao: float = 25.0) -> Dict[str, Any]:
    txns: Dict[str, Any] = {"h24": {"buys": 120, "sells": 100}}
    if transacoes_h1 is not None:
        txns["h1"] = transacoes_h1
    par = {
        "chainId": "arbitrum",
        "dexId": "uniswap",
        "labels": ["v3"],
        "pairAddress": "0x" + "6b" * 20,
        "baseToken": {"address": ENDERECO_RECONF, "name": "Alfa", "symbol": "ALF"},
        "quoteToken": {"address": WETH_ARBITRUM, "name": "Wrapped Ether", "symbol": "WETH"},
        "priceNative": "0.001",
        "priceUsd": "2.0",
        "txns": txns,
        "volume": {"h24": 50000.0},
        "priceChange": {"h24": 1.0},
        "liquidity": {"usd": 2 * liquidez_cotacao * 2000.0, "base": 1000.0, "quote": liquidez_cotacao},
        "pairCreatedAt": 1700000000000,
    }
    if h1 is not None:
        par["priceChange"]["h1"] = h1
    return par


def membro_reconfirmacao() -> Dict[str, Any]:
    par = mercado.extrair_par(par_reconfirmacao(0.5, {"buys": 3, "sells": 2}))
    return {
        "asset_key": comum.asset_key("arbitrum", ENDERECO_RECONF),
        "pares": [par],
        "definicao_pares": "todos_os_pares",
        "liquidez_soma_usd": 2 * 25.0 * 2000.0,
        "fontes": {"dexscreener": {"source_url": URL_RECONF, "observed_at": "2026-12-07T10:00:00Z"}},
        "observed_at": "2026-12-07T10:00:00Z",
    }


def par_c(liquidez_usd: float, liquidez_cotacao: float, rotulo: str = "v3", digitos: str = "99") -> Dict[str, Any]:
    return {
        "chainId": "ethereum",
        "dexId": "uniswap",
        "labels": [rotulo],
        "pairAddress": "0x" + digitos * 20,
        "baseToken": {"address": ENDERECO_C, "symbol": "SINT", "name": "Sintetico"},
        "quoteToken": {"address": COTACAO_C, "symbol": "WETH"},
        "priceUsd": "0.001",
        "priceNative": "0.000001",
        "liquidity": {"usd": liquidez_usd, "base": 1000.0, "quote": liquidez_cotacao},
        "txns": {"h24": {"buys": 12, "sells": 11}, "h1": {"buys": 1, "sells": 1}},
        "volume": {"h24": 1000.0},
        "priceChange": {"h1": 0.1, "h24": 1.0},
        "pairCreatedAt": 1700000000000,
    }


class TesteM6ReconfirmacaoSemH1(CasoComDados):
    def reconfirmar_com(self, par: Dict[str, Any], protocolo: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        pasta = self.criar_fixtures([resposta_fixture(URL_RECONF, [par])])
        cliente = http_util.Cliente(offline=True, fixtures=pasta, hosts_permitidos=http_util.HOSTS_DESCOBERTA)
        return reconfirmar.reconfirmar(cliente, [membro_reconfirmacao()], protocolo or copia_do_protocolo())[0]

    def test_sem_h1_e_sem_negociacao_na_hora_nao_dispara_e_ganha_rotulo(self):
        resultado = self.reconfirmar_com(par_reconfirmacao(None, {"buys": 0, "sells": 0}))
        self.assertEqual(resultado["status"], "OK", resultado)
        self.assertEqual(resultado["rotulos"], ["h1_sem_negociacao_1h"])
        self.assertEqual(resultado["motivo"], "liquidez reconfirmada; variação h1 sem dado")
        self.assertTrue(comum.eh_sem_dado(resultado["variacao_h1"]))
        self.assertEqual(resultado["transacoes_h1"]["valor"], {"compras": 0, "vendas": 0})
        self.assertEqual(resultado["transacoes_h1"]["source_url"], URL_RECONF)

    def test_sem_h1_com_negociacao_na_hora_vira_nao_verificado(self):
        for transacoes in ({"buys": 3, "sells": 2}, {"buys": 0, "sells": 1}, {"buys": 1, "sells": 0}):
            with self.subTest(transacoes=transacoes):
                resultado = self.reconfirmar_com(par_reconfirmacao(None, transacoes))
                self.assertEqual(resultado["status"], "NAO_VERIFICADO", resultado)
                self.assertIn("negociação na última hora", resultado["motivo"])
                self.assertEqual(resultado["rotulos"], [])

    def test_sem_h1_e_sem_txns_h1_vira_nao_verificado(self):
        for transacoes in (None, {"buys": 0}, {"sells": 0}, {"buys": None, "sells": 0}):
            with self.subTest(transacoes=transacoes):
                resultado = self.reconfirmar_com(par_reconfirmacao(None, transacoes))
                self.assertEqual(resultado["status"], "NAO_VERIFICADO", resultado)
                self.assertIn("transações da última hora sem dado", resultado["motivo"])
                self.assertTrue(comum.eh_sem_dado(resultado["transacoes_h1"]))

    def test_com_h1_a_regra_continua_igual(self):
        ok = self.reconfirmar_com(par_reconfirmacao(0.5, {"buys": 3, "sells": 2}))
        self.assertEqual((ok["status"], ok["motivo"], ok["rotulos"]), ("OK", "liquidez reconfirmada", []))
        retido = self.reconfirmar_com(par_reconfirmacao(-60.0, {"buys": 0, "sells": 0}))
        self.assertEqual(retido["status"], "RETIDO_RECONFIRMACAO")

    def test_queda_de_liquidez_continua_retendo_antes_do_h1(self):
        resultado = self.reconfirmar_com(par_reconfirmacao(None, {"buys": 0, "sells": 0}, liquidez_cotacao=10.0))
        self.assertEqual(resultado["status"], "RETIDO_RECONFIRMACAO", resultado)

    def test_h1_ausente_fora_do_suportado_e_erro_de_configuracao(self):
        for valor in (None, "ok_com_motivo", "nv_sempre"):
            with self.subTest(valor=valor):
                protocolo = copia_do_protocolo()
                if valor is None:
                    protocolo["reconfirmacao"].pop("h1_ausente")
                else:
                    protocolo["reconfirmacao"]["h1_ausente"] = valor
                with self.assertRaises(ValueError):
                    self.reconfirmar_com(par_reconfirmacao(0.5, {"buys": 0, "sells": 0}), protocolo)


class BaseDescobertaDecisoes(BaseDescoberta):
    def rodar_com_modulos(self, modulos: Dict[str, Any], *argv: str, caminho_protocolo: Optional[Path] = None, relogio: Any = None):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = descobrir.main(
                list(argv) + ["--offline", "--fixtures", str(self.fixtures_vazias)],
                dependencias=modulos,
                caminho_protocolo=caminho_protocolo,
                relogio=relogio,
            )
        return codigo, saida.getvalue()

    def inicios(self) -> List[Dict[str, Any]]:
        return [registro for registro in self.execucoes() if registro.get("tipo") == "inicio"]

    def fins(self, run_id: str) -> List[Dict[str, Any]]:
        return [registro for registro in self.execucoes() if registro.get("tipo") == "fim" and registro.get("run_id") == run_id]

    def estado_dos_estagios(self, run_id: str) -> Dict[str, str]:
        estado = descobrir.ler_estado(run_id)
        return {nome: estado["estagios"][nome]["estado"] for nome in descobrir.ESTAGIOS}


class TesteM6NaDescoberta(BaseDescobertaDecisoes):
    def test_rotulo_h1_sem_negociacao_aparece_nas_lacunas_do_cartao(self):
        cenario = CenarioFalso(tokens_padrao())

        def com_rotulo(cliente, finalistas, protocolo):
            return [dict(item, rotulos=["h1_sem_negociacao_1h"]) for item in cenario.reconfirmar(cliente, finalistas, protocolo)]

        modulos = cenario.modulos()
        modulos["reconfirmar"] = types.SimpleNamespace(reconfirmar=com_rotulo)
        codigo, saida = self.rodar_com_modulos(modulos, "tudo")
        self.assertEqual(codigo, 0, saida)
        self.assertIn("reconfirmação: h1_sem_negociacao_1h", saida)
        resumo = descobrir.ler_checkpoint(self.ultima_run(), "resumo_llm.json")
        self.assertTrue(any("h1_sem_negociacao_1h" in lacuna for lacuna in resumo["cartoes"][0]["lacunas"]))
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])

    def test_h1_ausente_mal_configurado_sai_com_dois_antes_de_abrir_a_run(self):
        cenario = CenarioFalso(tokens_padrao())
        modulos = cenario.modulos()
        modulos["reconfirmar"] = reconfirmar
        caminho = self.protocolo_modificado(reconfirmacao__h1_ausente="ok_com_motivo")
        codigo, saida = self.rodar_com_modulos(modulos, "tudo", caminho_protocolo=caminho)
        self.assertEqual(codigo, 2, saida)
        self.assertIn("reconfirmacao.h1_ausente", saida)
        self.assertEqual(self.inicios(), [])
        self.assertEqual(cenario.chamadas["filtrar_u1_u4"], 0)


class TesteM8RetomadaNoMesmoDiaUtc(BaseDescobertaDecisoes):
    def test_estagio_em_outro_dia_utc_recusa_com_um_e_marca_falha(self):
        cenario = CenarioFalso(tokens_padrao())
        self.definir_agora("2026-12-07T23:50:00Z")
        self.assertEqual(self.rodar(cenario, "coletar")[0], 0)
        run_id = self.ultima_run()
        self.definir_agora("2026-12-08T00:05:00Z")
        codigo, saida = self.rodar(cenario, "universo", "--run-id", run_id)
        self.assertEqual(codigo, 1, saida)
        self.assertIn("mesmo dia UTC", saida)
        self.assertEqual(cenario.chamadas["filtrar_u1_u4"], 0)
        fins = self.fins(run_id)
        self.assertEqual(len(fins), 1)
        self.assertEqual(fins[0]["status"], "falhou")
        self.assertIn("mesmo dia UTC", fins[0]["erros"][0])
        self.assertEqual(descobrir.ler_estado(run_id)["status"], "falhou")
        self.assertEqual(self.estado_dos_estagios(run_id)["universo"], "pendente")
        self.assertEqual(self.rodar(cenario, "universo", "--run-id", run_id)[0], 1)
        self.assertEqual(len(self.fins(run_id)), 1)
        self.assertEqual(self.rodar(cenario, "coletar")[0], 0)
        self.assertNotEqual(self.ultima_run(), run_id)

    def test_estagio_sem_run_id_tambem_respeita_o_dia_utc(self):
        cenario = CenarioFalso(tokens_padrao())
        self.assertEqual(self.rodar(cenario, "coletar")[0], 0)
        run_id = self.ultima_run()
        self.definir_agora("2026-12-09T08:00:00Z")
        codigo, saida = self.rodar(cenario, "tudo")
        self.assertEqual(codigo, 1, saida)
        self.assertEqual(self.fins(run_id)[0]["status"], "falhou")
        self.assertEqual(cenario.chamadas["executar_gate"], 0)

    def test_mesmo_dia_utc_em_outra_hora_continua(self):
        cenario = CenarioFalso(tokens_padrao())
        self.definir_agora("2026-12-07T00:01:00Z")
        self.assertEqual(self.rodar(cenario, "coletar")[0], 0)
        run_id = self.ultima_run()
        self.definir_agora("2026-12-07T23:59:00Z")
        codigo, saida = self.rodar(cenario, "tudo", "--run-id", run_id)
        self.assertEqual(codigo, 0, saida)
        self.assertEqual(self.fins(run_id)[0]["status"], "ok")

    def test_estagio_ja_concluido_em_outro_dia_nao_e_refeito_nem_falha(self):
        cenario = CenarioFalso(tokens_padrao())
        self.assertEqual(self.rodar(cenario, "tudo")[0], 0)
        run_id = self.ultima_run()
        self.definir_agora("2026-12-08T12:00:00Z")
        codigo, saida = self.rodar(cenario, "exibir", "--run-id", run_id)
        self.assertEqual(codigo, 0, saida)
        self.assertEqual(self.fins(run_id)[0]["status"], "ok")

    def test_retomada_fora_do_suportado_e_erro_de_configuracao(self):
        for valor in ("24h", None):
            with self.subTest(valor=valor):
                self.trocar_pasta_dados()
                caminho = self.protocolo_modificado(estagios__retomada=valor)
                codigo, saida = self.rodar(CenarioFalso(tokens_padrao()), "coletar", caminho_protocolo=caminho)
                self.assertEqual(codigo, 2, saida)
                self.assertIn("estagios.retomada", saida)
                self.assertEqual(self.inicios(), [])


class TesteR5CopiaNoInicio(BaseDescobertaDecisoes):
    def test_inicio_guarda_copia_dos_parametros_de_desfechos(self):
        self.assertEqual(self.rodar(CenarioFalso(tokens_padrao()), "coletar")[0], 0)
        inicio = self.inicios()[-1]
        self.assertEqual(
            inicio["parametros_desfechos"],
            {"desfechos": PROTOCOLO_ATUAL["desfechos"], "gate": {"liq_razao_v2_max": PROTOCOLO_ATUAL["gate"]["liq_razao_v2_max"]}},
        )
        valido, erros = cadeia.verificar(descobrir.caminho_execucoes())
        self.assertTrue(valido, erros)

    def test_copia_segue_o_protocolo_da_run(self):
        caminho = self.protocolo_modificado(desfechos__custo_fixo_pct=7.5)
        self.assertEqual(self.rodar(CenarioFalso(tokens_padrao()), "coletar", caminho_protocolo=caminho)[0], 0)
        self.assertEqual(self.inicios()[-1]["parametros_desfechos"]["desfechos"]["custo_fixo_pct"], 7.5)


class TesteD8Preparar(BaseDescobertaDecisoes):
    def test_preparar_roda_ate_o_sinal_e_nunca_gate_nem_exibir(self):
        cenario = CenarioFalso(tokens_padrao())
        codigo, saida = self.rodar(cenario, "preparar")
        self.assertEqual(codigo, 0, saida)
        run_id = self.ultima_run()
        self.assertEqual(
            self.estado_dos_estagios(run_id),
            {"coletar": "concluido", "universo": "concluido", "sinal": "concluido", "gate": "pendente", "exibir": "pendente"},
        )
        self.assertEqual(cenario.chamadas["executar_gate"], 0)
        self.assertEqual(cenario.chamadas["reconfirmar"], 0)
        self.assertEqual(self.fins(run_id), [])
        self.assertIn(f"descobrir.py gate --run-id {run_id}", saida)
        self.assertIn("mesmo dia UTC", saida)
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])

    def test_preparar_continua_a_run_aberta_do_dia(self):
        cenario = CenarioFalso(tokens_padrao())
        self.assertEqual(self.rodar(cenario, "coletar")[0], 0)
        run_id = self.ultima_run()
        codigo, saida = self.rodar(cenario, "preparar")
        self.assertEqual(codigo, 0, saida)
        self.assertEqual(self.ultima_run(), run_id)
        self.assertEqual(len(self.inicios()), 1)
        self.assertEqual(cenario.chamadas["baixar_markets"], 1)
        self.assertEqual(self.estado_dos_estagios(run_id)["sinal"], "concluido")

    def test_preparar_repete_o_estagio_parcial_no_mesmo_processo(self):
        cenario = CenarioFalso(tokens_padrao())
        original = cenario.baixar_coins_list

        def instavel(cliente, protocolo):
            cenario.chamadas["instavel"] += 1
            if cenario.chamadas["instavel"] == 1:
                raise http_util.HostParado("api.coingecko.com")
            return original(cliente, protocolo)

        cenario.baixar_coins_list = instavel
        codigo, saida = self.rodar(cenario, "preparar")
        self.assertEqual(codigo, 0, saida)
        self.assertEqual(cenario.chamadas["instavel"], 2)
        self.assertEqual(cenario.chamadas["baixar_markets"], 1)
        self.assertIn(f"nova tentativa 2 de {descobrir.TENTATIVAS_MAXIMAS_PREPARAR}", saida)
        self.assertEqual(self.estado_dos_estagios(self.ultima_run())["sinal"], "concluido")

    def test_preparar_renova_o_orcamento_a_cada_tentativa(self):
        cenario = CenarioFalso(tokens_padrao())
        relogio = Relogio()
        original = cenario.baixar_markets

        def lento(cliente, protocolo, paginas_amostra_mcap_zero=0):
            relogio.valor += 500.0
            return original(cliente, protocolo, paginas_amostra_mcap_zero=paginas_amostra_mcap_zero)

        cenario.baixar_markets = lento
        codigo, saida = self.rodar(cenario, "preparar", relogio=relogio)
        self.assertEqual(codigo, 0, saida)
        self.assertIn("estágio coletar parcial", saida)
        self.assertEqual(cenario.chamadas["baixar_markets"], 1)
        self.assertEqual(self.estado_dos_estagios(self.ultima_run())["sinal"], "concluido")

    def test_preparar_para_no_teto_de_tentativas_com_codigo_tres(self):
        cenario = CenarioFalso(tokens_padrao())

        def sempre_parado(_cliente, _protocolo):
            cenario.chamadas["parado"] += 1
            raise http_util.HostParado("api.coingecko.com")

        cenario.baixar_coins_list = sempre_parado
        codigo, saida = self.rodar(cenario, "preparar")
        self.assertEqual(codigo, 3, saida)
        self.assertEqual(cenario.chamadas["parado"], descobrir.TENTATIVAS_MAXIMAS_PREPARAR)
        self.assertEqual(self.estado_dos_estagios(self.ultima_run())["coletar"], "parcial")

    def test_preparar_marca_run_de_outro_dia_como_falha_e_abre_outra(self):
        cenario = CenarioFalso(tokens_padrao())
        self.assertEqual(self.rodar(cenario, "coletar")[0], 0)
        antiga = self.ultima_run()
        self.definir_agora("2026-12-08T10:00:00Z")
        codigo, saida = self.rodar(cenario, "preparar")
        self.assertEqual(codigo, 0, saida)
        self.assertEqual(self.fins(antiga)[0]["status"], "falhou")
        self.assertIn("mesmo dia UTC", self.fins(antiga)[0]["erros"][0])
        nova = self.ultima_run()
        self.assertNotEqual(nova, antiga)
        self.assertEqual(self.estado_dos_estagios(nova)["sinal"], "concluido")
        self.assertTrue(self.inicios()[-1]["as_of_utc"].startswith("2026-12-08"))

    def test_preparar_respeita_o_cooldown_de_lista(self):
        cenario = CenarioFalso(tokens_padrao())
        self.assertEqual(self.rodar(cenario, "tudo", como_run_real=True)[0], 0)
        self.definir_agora("2026-12-09T10:00:00Z")
        codigo, saida = self.rodar(cenario, "preparar", como_run_real=True)
        self.assertEqual(codigo, 0, saida)
        self.assertIn("COOLDOWN", saida)
        self.assertEqual(len(self.inicios()), 1)
        self.assertEqual(cenario.chamadas["baixar_markets"], 1)

    def test_preparar_nao_aceita_run_id_nem_retomada_mal_configurada(self):
        cenario = CenarioFalso(tokens_padrao())
        self.assertEqual(self.rodar(cenario, "preparar", "--run-id", "20261207T120000Z-abcdef12")[0], 2)
        caminho = self.protocolo_modificado(estagios__retomada="48h")
        self.assertEqual(self.rodar(cenario, "preparar", caminho_protocolo=caminho)[0], 2)
        self.assertEqual(self.inicios(), [])


class BaseDesfechosDecisoes(BaseDesfechos):
    def gravar_run_com_copia(
        self,
        copia: Optional[Dict[str, Any]],
        membros: List[Dict[str, Any]],
        run_id: str = RUN_ID,
        as_of: str = "2026-08-31T12:00:00Z",
        protocolo_sha256: str = SHA_PROTOCOLO_ATUAL,
    ) -> None:
        caminho = desfechos.caminho_execucoes()
        inicio = {"tipo": "inicio", "run_id": run_id, "as_of_utc": as_of, "coorte": True, "protocolo_versao": PROTOCOLO_ATUAL["versao"], "protocolo_sha256": protocolo_sha256}
        if copia is not None:
            inicio["parametros_desfechos"] = copia
        cadeia.acrescentar(caminho, inicio)
        cadeia.acrescentar(
            caminho,
            {"tipo": "estagio", "estagio": "coletar", "run_id": run_id, "btc_usd": comum.valor(100000.0, "https://api.coingecko.com/api/v3/coins/markets", as_of)},
        )
        sha_u_t = self.gravar_u_t(run_id, membros)
        cadeia.acrescentar(caminho, {"tipo": "estagio", "estagio": "universo", "run_id": run_id, "protocolo_sha256": protocolo_sha256, "u_t_sha256": sha_u_t, "n_membros": len(membros)})
        cadeia.acrescentar(caminho, {"tipo": "fim", "run_id": run_id, "exibidos": 0})

    def copia(self, **alteracoes: Any) -> Dict[str, Any]:
        secao = dict(copia_do_protocolo()["desfechos"])
        secao.update(alteracoes)
        return {"desfechos": secao, "gate": {"liq_razao_v2_max": PROTOCOLO_ATUAL["gate"]["liq_razao_v2_max"]}}

    def provisorias(self) -> List[Dict[str, Any]]:
        return cadeia.ler(desfechos.caminho_provisorios())

    def coletar_c(self, pares: List[Dict[str, Any]], extras: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        respostas = [resposta_fixture(url_dex("ethereum", ENDERECO_C), pares)] + list(extras or [])
        return desfechos.coletar(self.cliente(respostas), comum.hoje_utc())

    def linhas_de(self, chave: str) -> List[Dict[str, Any]]:
        return [linha for linha in self.linhas_desfechos() if linha["asset_key"] == chave and linha["horizonte_meses"] == 3]


class TesteR1MorteConservadoraEReportada(BaseDesfechosDecisoes):
    def setUp(self):
        super().setUp()
        self.definir_agora("2026-11-30T12:00:00Z")
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])

    def test_conservadora_abaixo_e_reportada_acima_vira_sem_dado(self):
        resumo = self.coletar_c([par_c(5000.0, 0.2)])
        self.assertEqual((resumo["morto"], resumo["sem_dado"], resumo["provisorias"]), (0, 1, 0), resumo)
        linha = self.por_chave(CHAVE_C)
        self.assertEqual(linha["estado"], "sem_dado")
        self.assertIn("morte não confirmada", linha["motivo"])
        self.assertIn("reportada não", linha["motivo"])
        self.assertIsNone(linha["retorno_liquido_vs_btc"]["valor"])
        self.assertEqual(self.provisorias(), [])

    def test_conservadora_sem_dado_vira_sem_dado(self):
        sem_cotacao = par_c(500.0, 0.2)
        sem_cotacao["liquidity"] = {"usd": 500.0}
        self.coletar_c([sem_cotacao])
        linha = self.por_chave(CHAVE_C)
        self.assertEqual(linha["estado"], "sem_dado")
        self.assertIn("morte não confirmada", linha["motivo"])
        self.assertIn("conservadora sem dado", linha["motivo"])
        self.assertEqual(self.provisorias(), [])

    def test_as_duas_abaixo_viram_leitura_de_morte_com_as_duas_medidas(self):
        resumo = self.coletar_c([par_c(900.0, 0.2)])
        self.assertEqual(resumo["provisorias"], 1, resumo)
        self.assertEqual(self.linhas_desfechos(), [])
        leitura = self.provisorias()[0]
        self.assertAlmostEqual(leitura["liquidez_conservadora"]["valor"], 400.0, places=6)
        self.assertAlmostEqual(leitura["liquidez_reportada"]["valor"], 900.0, places=6)
        for campo in ("liquidez_conservadora", "liquidez_reportada"):
            self.assertEqual(leitura[campo]["source_url"], url_dex("ethereum", ENDERECO_C))
            self.assertTrue(leitura[campo]["observed_at"])

    def test_morte_regra_fora_do_suportado_e_erro_de_configuracao(self):
        for alteracao in ({"morte_regra": "conservadora"}, {"morte_regra": None}, {"morte_leituras_min": 0}, {"morte_leituras_min": "2"}):
            with self.subTest(alteracao=alteracao):
                editado = copia_do_protocolo()
                editado["desfechos"].update(alteracao)
                with self.assertRaises(ValueError):
                    desfechos.coletar(self.cliente([]), comum.hoje_utc(), protocolo=editado, protocolo_sha256=SHA_PROTOCOLO_ATUAL)
                self.assertEqual(self.linhas_desfechos(), [])


class TesteR2DuasLeiturasEmDiasDiferentes(BaseDesfechosDecisoes):
    def setUp(self):
        super().setUp()
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])
        self.definir_agora("2026-11-30T12:00:00Z")
        primeira = self.coletar_c([])
        self.assertEqual(primeira["provisorias"], 1, primeira)

    def test_primeira_leitura_fica_fora_de_desfechos_e_continua_pendente(self):
        self.assertEqual(self.linhas_desfechos(), [])
        registros = self.provisorias()
        self.assertEqual(len(registros), 1)
        self.assertEqual(registros[0]["tipo"], "leitura_morte")
        self.assertEqual((registros[0]["run_id"], registros[0]["asset_key"], registros[0]["horizonte_meses"]), (RUN_ID, CHAVE_C, 3))
        self.assertEqual(registros[0]["dia_utc"], "2026-11-30")
        self.assertEqual(registros[0]["protocolo_sha256"], SHA_PROTOCOLO_ATUAL)
        self.assertTrue(cadeia.verificar(desfechos.caminho_provisorios())[0])
        devidos = [item for item in desfechos.pendentes("2026-11-30") if item["data_alvo"] <= "2026-11-30"]
        self.assertEqual([(item["asset_key"], item["horizonte_meses"]) for item in devidos], [(CHAVE_C, 3)])
        self.assertIn("mortes provisórias aguardando", desfechos.texto_do_resumo(desfechos.resumir("2026-11-30")))

    def test_segunda_leitura_no_mesmo_dia_nao_confirma_nem_duplica(self):
        self.definir_agora("2026-11-30T20:00:00Z")
        resumo = self.coletar_c([])
        self.assertEqual((resumo["provisorias"], resumo["gravadas"]), (1, 0), resumo)
        self.assertEqual(self.linhas_desfechos(), [])
        self.assertEqual(len(self.provisorias()), 1)

    def test_segunda_leitura_em_outro_dia_confirma_citando_as_duas(self):
        self.definir_agora("2026-12-01T09:00:00Z")
        resumo = self.coletar_c([par_c(300.0, 0.15)])
        self.assertEqual((resumo["morto"], resumo["provisorias"]), (1, 0), resumo)
        linha = self.por_chave(CHAVE_C)
        self.assertEqual(linha["estado"], "morto")
        self.assertEqual(linha["retorno_liquido_vs_btc"]["valor"], -1.0)
        self.assertEqual(linha["data_efetiva"], "2026-12-01")
        dias = [leitura["dia_utc"] for leitura in linha["leituras_morte"]]
        self.assertEqual(dias, ["2026-11-30", "2026-12-01"])
        for leitura in linha["leituras_morte"]:
            self.assertEqual(leitura["source_url"], url_dex("ethereum", ENDERECO_C))
            self.assertTrue(leitura["observed_at"])
        self.assertEqual([citacao["dia_utc"] for citacao in linha["retorno_liquido_vs_btc"]["leituras"]], dias)
        self.assertEqual(len(desfechos.pendentes("2026-12-01")), 2)
        self.assertTrue(cadeia.verificar(desfechos.caminho_desfechos())[0])

    def test_liquidez_de_volta_na_segunda_leitura_grava_o_desfecho_normal(self):
        self.definir_agora("2026-12-01T09:00:00Z")
        grande = par_c(50000.0, 25.0, digitos="98")
        bitcoin = resposta_fixture(url_serie("bitcoin", 2), serie({"2026-11-30": 100000.0, "2026-12-01": 100000.0}))
        resumo = self.coletar_c([grande], [bitcoin])
        self.assertEqual((resumo["ok"], resumo["morto"]), (1, 0), resumo)
        linha = self.por_chave(CHAVE_C)
        self.assertEqual(linha["estado"], "ok")
        self.assertAlmostEqual(linha["retorno_bruto_vs_btc"]["valor"], 1.0, places=9)
        self.assertEqual([leitura["dia_utc"] for leitura in linha["leituras_morte_provisorias"]], ["2026-11-30"])

    def test_janela_fechada_sem_segunda_leitura_vira_sem_dado(self):
        self.definir_agora("2026-12-03T12:00:00Z")
        resumo = desfechos.coletar(self.cliente([]), comum.hoje_utc())
        self.assertEqual((resumo["sem_dado"], resumo["morto"]), (1, 0), resumo)
        linha = self.por_chave(CHAVE_C)
        self.assertEqual(linha["estado"], "sem_dado")
        self.assertIn("morte não confirmada dentro da tolerância", linha["motivo"])
        self.assertIn("2026-12-02", linha["motivo"])
        self.assertIsNone(linha["retorno_liquido_vs_btc"]["valor"])
        self.assertEqual([leitura["dia_utc"] for leitura in linha["leituras_morte_provisorias"]], ["2026-11-30"])

    def test_resposta_fora_do_formato_na_segunda_coleta_continua_adiada(self):
        self.definir_agora("2026-12-01T09:00:00Z")
        resumo = self.coletar_c({"error": "x"})
        self.assertEqual((resumo["adiadas"], resumo["gravadas"]), (1, 0), resumo)
        self.assertEqual(self.linhas_desfechos(), [])
        self.assertEqual(len(self.provisorias()), 1)

    def test_cadeia_das_leituras_provisorias_e_conferida(self):
        caminho = desfechos.caminho_provisorios()
        caminho.write_text(caminho.read_text(encoding="utf-8").replace("2026-11-30", "2026-11-29", 1), encoding="utf-8")
        self.definir_agora("2026-12-01T09:00:00Z")
        with self.assertRaises(ValueError):
            self.coletar_c([])
        pasta = self.criar_fixtures([resposta_fixture(url_dex("ethereum", ENDERECO_C), [])])
        codigo, _saida, erro = saida_de(desfechos.main, ["coletar", "--offline", "--fixtures", str(pasta)])
        self.assertEqual(codigo, 1, erro)
        self.assertIn("desfechos_provisorios.jsonl", erro)
        self.assertEqual(self.linhas_desfechos(), [])

    def test_cli_informa_a_leitura_provisoria_e_sai_com_zero(self):
        self.trocar_dados_e_regravar()
        pasta = self.criar_fixtures([resposta_fixture(url_dex("ethereum", ENDERECO_C), [])])
        codigo, saida, erro = saida_de(desfechos.main, ["coletar", "--offline", "--fixtures", str(pasta)])
        self.assertEqual(codigo, 0, (saida, erro))
        self.assertIn("provisórias 1", saida)
        self.assertIn("outro dia UTC", saida)
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])

    def trocar_dados_e_regravar(self) -> None:
        pasta = Path(self.criar_fixtures([])).parent / ("dados-" + os.urandom(4).hex())
        pasta.mkdir()
        self.addCleanup(__import__("shutil").rmtree, str(pasta), True)
        os.environ["CRIPTON_DATA"] = str(pasta)
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])


class TesteR5MedicaoAutocontida(BaseDesfechosDecisoes):
    def respostas_a(self) -> List[Dict[str, Any]]:
        return [
            resposta_fixture(url_serie("tok-a", 8), serie({"2026-11-30": 3.0})),
            resposta_fixture(url_serie("bitcoin", 8), serie({"2026-11-30": 100000.0})),
        ]

    def test_copia_no_inicio_mede_mesmo_com_protocolo_editado(self):
        self.gravar_run_com_copia(self.copia(custo_fixo_pct=10.0), [self.membro(CHAVE_A, "tok-a", 1.0)], protocolo_sha256="f" * 64)
        resumo = desfechos.coletar(self.cliente(self.respostas_a()), comum.hoje_utc())
        self.assertEqual(resumo["coortes_bloqueadas"], {}, resumo)
        linha = self.por_chave(CHAVE_A)
        self.assertEqual(linha["estado"], "ok")
        self.assertEqual(linha["parametros_origem"], "copia_no_inicio")
        self.assertEqual(linha["protocolo_sha256"], "f" * 64)
        self.assertEqual(linha["custos"]["pct_ida_e_volta"], 10.0)
        self.assertAlmostEqual(linha["retorno_liquido_vs_btc"]["valor"], 3.0 * 0.9 - 1.0, places=9)

    def test_run_antiga_sem_copia_continua_bloqueada_com_protocolo_editado(self):
        self.gravar_run_com_copia(None, [self.membro(CHAVE_A, "tok-a", 1.0)], protocolo_sha256="f" * 64)
        resumo = desfechos.coletar(self.cliente(self.respostas_a()), comum.hoje_utc())
        self.assertIn(RUN_ID, resumo["coortes_bloqueadas"])
        self.assertEqual(self.linhas_desfechos(), [])

    def test_run_antiga_sem_copia_usa_o_arquivo_do_protocolo(self):
        self.gravar_run_com_copia(None, [self.membro(CHAVE_A, "tok-a", 1.0)])
        desfechos.coletar(self.cliente(self.respostas_a()), comum.hoje_utc())
        self.assertEqual(self.por_chave(CHAVE_A)["parametros_origem"], "arquivo_do_protocolo")

    def test_horizontes_da_copia_definem_os_pendentes(self):
        self.gravar_run_com_copia(self.copia(horizontes_meses=[1]), [self.membro(CHAVE_A, "tok-a", 1.0)])
        lista = desfechos.pendentes("2026-12-07")
        self.assertEqual([(item["horizonte_meses"], item["data_alvo"]) for item in lista], [(1, "2026-09-30")])

    def test_copia_com_leituras_min_um_confirma_na_primeira_leitura(self):
        self.definir_agora("2026-11-30T12:00:00Z")
        self.gravar_run_com_copia(self.copia(morte_leituras_min=1), [self.membro(CHAVE_C, None, 0.0005)])
        resumo = self.coletar_c([])
        self.assertEqual((resumo["morto"], resumo["provisorias"]), (1, 0), resumo)
        self.assertEqual(len(self.por_chave(CHAVE_C)["leituras_morte"]), 1)

    def test_copia_com_regra_de_morte_invalida_sai_com_dois(self):
        self.definir_agora("2026-11-30T12:00:00Z")
        self.gravar_run_com_copia(self.copia(morte_regra="reportada"), [self.membro(CHAVE_C, None, 0.0005)])
        pasta = self.criar_fixtures([resposta_fixture(url_dex("ethereum", ENDERECO_C), [])])
        codigo, saida, erro = saida_de(desfechos.main, ["coletar", "--offline", "--fixtures", str(pasta)])
        self.assertEqual(codigo, 2, (saida, erro))
        self.assertIn("desfechos.morte_regra", erro)
        self.assertEqual(self.linhas_desfechos(), [])
        self.assertEqual(self.provisorias(), [])


class TesteD9ResumoExploratorio(BaseDesfechosDecisoes):
    def test_resumo_diz_que_a_descoberta_e_exploratoria(self):
        texto = desfechos.texto_do_resumo(desfechos.resumir("2026-12-07"))
        linhas = [linha for linha in texto.splitlines() if "H-D-F exploratória" in linha]
        self.assertEqual(len(linhas), 1, texto)
        self.assertIn("lista de investigação sem hipótese confirmatória", linhas[0])
        self.assertIn(PROTOCOLO_ATUAL["avaliacao"]["h_d_f_motivo"], linhas[0])
        self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])
        codigo, saida, _erro = saida_de(desfechos.main, ["resumo", "--data", "2026-12-07"])
        self.assertEqual(codigo, 0)
        self.assertIn("H-D-F exploratória", saida)

    def test_marca_diferente_de_false_ou_motivo_vazio_e_erro_de_configuracao(self):
        casos = (
            ("h_d_f_confirmatoria", True),
            ("h_d_f_confirmatoria", None),
            ("h_d_f_confirmatoria", "false"),
            ("h_d_f_motivo", ""),
            ("h_d_f_motivo", None),
        )
        for chave, valor in casos:
            with self.subTest(chave=chave, valor=valor):
                protocolo = copia_do_protocolo()
                if valor is None:
                    protocolo["avaliacao"].pop(chave)
                else:
                    protocolo["avaliacao"][chave] = valor
                with self.assertRaises(ValueError) as contexto:
                    desfechos.resumir("2026-12-07", protocolo)
                self.assertIn(f"avaliacao.{chave}", str(contexto.exception))
                with self.assertRaises(descobrir.ErroDescoberta) as partida:
                    descobrir.conferir_configuracao_da_descoberta(protocolo)
                self.assertEqual(partida.exception.codigo, 2)
                with mock.patch.object(desfechos.modulo_protocolo, "carregar", return_value=(protocolo, SHA_PROTOCOLO_ATUAL)):
                    for comando in (["resumo", "--data", "2026-12-07"], ["pendentes", "--data", "2026-12-07"]):
                        codigo, saida, erro = saida_de(desfechos.main, comando)
                        self.assertEqual(codigo, 2, saida + erro)
                        self.assertIn(f"avaliacao.{chave}", erro)


class TesteDesfechosSemDevidoNaoFazNada(BaseDesfechosDecisoes):
    def test_sem_desfecho_devido_nao_chama_rede_nem_grava(self):
        self.definir_agora("2026-11-29T12:00:00Z")
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])
        cliente = self.cliente([])
        resumo = desfechos.coletar(cliente, comum.hoje_utc())
        self.assertEqual((resumo["devidos"], resumo["gravadas"], resumo["provisorias"]), (0, 0, 0))
        self.assertEqual(cliente.hosts_usados(), [])
        self.assertFalse(desfechos.caminho_desfechos().exists())
        self.assertFalse(desfechos.caminho_provisorios().exists())


class TesteDesfechosConferemOProtocoloSemDevido(BaseDesfechosDecisoes):
    def test_protocolo_mal_configurado_sai_com_2_mesmo_sem_desfecho_devido(self):
        pasta = self.criar_fixtures([])
        for alteracao in ({"morte_regra": "conservadora"}, {"morte_leituras_min": 0}):
            with self.subTest(alteracao=alteracao):
                editado = copia_do_protocolo()
                editado["desfechos"].update(alteracao)
                with self.assertRaises(ValueError):
                    desfechos.coletar(self.cliente([]), comum.hoje_utc(), protocolo=editado, protocolo_sha256=SHA_PROTOCOLO_ATUAL)
                with mock.patch.object(desfechos.modulo_protocolo, "carregar", return_value=(editado, SHA_PROTOCOLO_ATUAL)):
                    for comando in (["coletar", "--offline", "--fixtures", str(pasta)], ["pendentes"], ["resumo"]):
                        codigo, saida, erro = saida_de(desfechos.main, comando)
                        self.assertEqual(codigo, 2, saida + erro)
                        self.assertIn("desfechos.morte_", erro)
                self.assertFalse(desfechos.caminho_desfechos().exists())
                self.assertFalse(desfechos.caminho_provisorios().exists())


class TesteD8Agendamento(CasoComDados):
    def plist(self, *argumentos: str):
        sem_variaveis_de_teste = {nome: valor for nome, valor in os.environ.items() if not nome.startswith("CRIPTON_")}
        with mock.patch.dict(os.environ, sem_variaveis_de_teste, clear=True):
            codigo, saida, erro = saida_de(agendamento.main, ["plist"] + list(argumentos))
        return codigo, (plistlib.loads(saida.encode("utf-8")) if codigo == 0 else None), erro

    def test_plist_com_variavel_de_teste_no_shell_sai_com_2_sem_imprimir(self):
        for nome in agendamento.VARIAVEIS_SO_DE_TESTE:
            for job in ("descoberta", "desfechos"):
                with self.subTest(variavel=nome, job=job), mock.patch.dict(os.environ, {nome: str(self.dados / "inexistente")}):
                    codigo, saida, erro = saida_de(agendamento.main, ["plist", job])
                    self.assertEqual(codigo, 2, erro)
                    self.assertEqual(saida, "")
                    self.assertIn(nome, erro)
                    self.assertIn("Nenhum plist foi impresso", erro)
                    self.assertEqual(linguagem.ocorrencias_proibidas(erro), [])

    def test_plist_da_descoberta_e_mensal_e_sem_variaveis_cripton(self):
        codigo, plist, erro = self.plist("descoberta")
        self.assertEqual(codigo, 0, erro)
        self.assertEqual(plist["Label"], "local.cripton.descoberta")
        self.assertEqual(plist["ProgramArguments"], ["/usr/bin/python3", str((PASTA_SCRIPTS / "agendamento.py").resolve()), "rodar", "descoberta"])
        self.assertEqual(plist["EnvironmentVariables"], {"PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(plist["StartCalendarInterval"], {"Day": 1, "Hour": 7, "Minute": 0})
        pasta = str((PASTA_SCRIPTS.parent / "data").resolve() / "agendamento") + os.sep
        self.assertTrue(plist["StandardOutPath"].startswith(pasta), plist)
        self.assertTrue(plist["StandardErrorPath"].startswith(pasta), plist)
        self.assertNotIn("CRIPTON", json.dumps(plist["EnvironmentVariables"]))
        self.assertIn("M8", erro)
        self.assertIn("07h de Brasília", erro)
        self.assertIn("até 21h de Brasília do mesmo dia", erro)
        self.assertEqual(linguagem.ocorrencias_proibidas(erro), [])

    def test_plist_da_descoberta_aceita_dia_e_hora(self):
        codigo, plist, erro = self.plist("descoberta", "--dia", "7", "--hora", "22")
        self.assertEqual(codigo, 0, erro)
        self.assertEqual(plist["StartCalendarInterval"], {"Day": 7, "Hour": 22, "Minute": 0})
        self.assertIn("do dia seguinte", erro)

    def test_plist_recusa_dia_e_hora_fora_da_faixa(self):
        for argumentos in (["descoberta", "--dia", "0"], ["descoberta", "--dia", "8"], ["descoberta", "--hora", "24"], ["desfechos", "--hora", "-1"]):
            with self.subTest(argumentos=argumentos):
                codigo, plist, _erro = self.plist(*argumentos)
                self.assertEqual(codigo, 2)
                self.assertIsNone(plist)

    def test_plist_dos_desfechos_e_diario(self):
        codigo, plist, erro = self.plist("desfechos")
        self.assertEqual(codigo, 0, erro)
        self.assertEqual(plist["Label"], "local.cripton.desfechos")
        self.assertEqual(plist["ProgramArguments"][2:], ["rodar", "desfechos"])
        self.assertEqual(plist["StartCalendarInterval"], {"Hour": 8, "Minute": 0})
        self.assertEqual(plist["EnvironmentVariables"], {"PYTHONDONTWRITEBYTECODE": "1"})
        self.assertIn("R2", erro)

    def test_plist_so_imprime_e_nao_grava_nada(self):
        antes = sorted(self.dados.rglob("*"))
        for job in ("descoberta", "desfechos"):
            self.assertEqual(self.plist(job)[0], 0)
        self.assertEqual(sorted(self.dados.rglob("*")), antes)

    def test_script_nao_instala_nem_toca_library(self):
        fonte = (PASTA_SCRIPTS / "agendamento.py").read_text(encoding="utf-8")
        for proibido in ("launchctl", "Library", "LaunchAgents", "os.system"):
            self.assertNotIn(proibido, fonte)

    def test_rodar_descoberta_executa_preparar_e_registra_a_execucao(self):
        comandos: List[List[str]] = []

        def falso(comando):
            comandos.append(list(comando))
            return 3

        codigo, _saida, _erro = saida_de(agendamento.main, ["rodar", "descoberta"], executar=falso)
        self.assertEqual(codigo, 3)
        self.assertEqual(comandos, [[sys.executable, str(PASTA_SCRIPTS / "descobrir.py"), "preparar"]])
        caminho = self.dados / "agendamento" / "execucoes.jsonl"
        self.assertTrue(cadeia.verificar(caminho)[0])
        registros = cadeia.ler(caminho)
        self.assertEqual(len(registros), 1)
        self.assertEqual((registros[0]["job"], registros[0]["comando"], registros[0]["codigo_saida"]), ("descoberta", ["descobrir.py", "preparar"], 3))
        self.assertEqual(registros[0]["inicio_utc"], AGORA_PADRAO)

    def test_rodar_desfechos_executa_coletar_que_nao_faz_nada_sem_devidos(self):
        ambiente = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", CRIPTON_OFFLINE="1", CRIPTON_FIXTURES=str(self.criar_fixtures([])))
        saidas: List[str] = []

        def em_subprocesso(comando):
            processo = subprocess.run(comando, capture_output=True, text=True, env=ambiente, timeout=120)
            saidas.append(processo.stdout + processo.stderr)
            return processo.returncode

        codigo, _saida, _erro = saida_de(agendamento.main, ["rodar", "desfechos"], executar=em_subprocesso)
        self.assertEqual(codigo, 0, saidas)
        self.assertIn("devidos 0", saidas[0])
        self.assertFalse((self.dados / "descoberta" / "desfechos.jsonl").exists())
        registros = cadeia.ler(self.dados / "agendamento" / "execucoes.jsonl")
        self.assertEqual([(registro["job"], registro["comando"], registro["codigo_saida"]) for registro in registros], [("desfechos", ["desfechos.py", "coletar"], 0)])

    def test_subprocesso_do_job_recebe_so_o_ambiente_do_plist_a_mais(self):
        verificacao = "import os, sys; sys.exit(0 if os.environ.get('PYTHONDONTWRITEBYTECODE') == '1' else 9)"
        self.assertEqual(agendamento.executar_subprocesso([sys.executable, "-c", verificacao]), 0)

    def test_help_sem_vocabulario_proibido(self):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            with self.assertRaises(SystemExit) as contexto:
                agendamento.main(["--help"])
        self.assertEqual(contexto.exception.code, 0)
        self.assertEqual(linguagem.ocorrencias_proibidas(saida.getvalue()), [])


class TesteReferenciaDaDescoberta(CasoComDados):
    def test_referencia_registra_as_decisoes_sem_vocabulario_proibido(self):
        texto = REFERENCIA.read_text(encoding="utf-8")
        for trecho in (
            "h1_sem_negociacao_1h",
            "mesmo dia UTC",
            "conservadora e a reportada",
            "desfechos_provisorios.jsonl",
            "parametros_desfechos",
            "lista de investigação sem hipótese confirmatória",
            "agendamento.py plist descoberta",
            "21h de Brasília",
            "descobrir.py preparar",
        ):
            self.assertTrue(trecho in texto, trecho)
        self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])
