from __future__ import annotations

import contextlib
import io
import json
import types
import unittest
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest import mock

from apoio import AGORA_PADRAO, CasoComDados, resposta_fixture
from test_descobrir import (
    URL_MARKETS_1,
    WETH_ARBITRUM,
    BaseDescoberta,
    CenarioFalso,
    Relogio,
    endereco_de,
    sinal_rank_correto,
    tokens_padrao,
    url_token_pairs,
    url_tokens,
)
from test_universo import membro_por_gecko, montar_universo

import cadeia
import comum
import descobrir
import gate
import http_util
import mercado
import protocolo as protocolo_descoberta
import reconfirmar
import universo
import verificar_funil

LIQUIDEZ_PARES_SINTETICOS = (104000.0, 1200000.0, 900000.0, 500000.0, 210000.0)


def par_formato_real(
    base: str,
    numero_par: int,
    liquidez_usd: float,
    h1: Optional[float] = None,
    compras_h1: int = 0,
    vendas_h1: int = 0,
    rede: str = "arbitrum",
    labels: Optional[List[str]] = None,
) -> Dict[str, Any]:
    par = {
        "chainId": comum.REDES[rede]["dexscreener"],
        "dexId": "uniswap",
        "pairAddress": endereco_de(numero_par),
        "labels": labels,
        "baseToken": {"address": base, "name": "Token Sintetico", "symbol": "TSI"},
        "quoteToken": {"address": WETH_ARBITRUM, "name": "Wrapped Ether", "symbol": "WETH"},
        "priceNative": "0.001",
        "priceUsd": "2.0",
        "txns": {
            "m5": {"buys": 0, "sells": 0},
            "h1": {"buys": compras_h1, "sells": vendas_h1},
            "h6": {"buys": 9, "sells": 21},
            "h24": {"buys": 150, "sells": 170},
        },
        "volume": {"h24": 48000.0, "h6": 22000.0},
        "priceChange": {"h6": -1.5, "h24": 2.0},
        "liquidity": {"usd": liquidez_usd, "base": liquidez_usd / 4.0, "quote": liquidez_usd / 4000.0},
        "fdv": 250000000,
        "marketCap": 100000000,
        "pairCreatedAt": 1700000000000,
    }
    if h1 is not None:
        par["priceChange"]["h1"] = h1
    return par


class QuedaSimulada(Exception):
    pass


class ClienteLento:
    def __init__(self, relogio: Relogio, segundos_por_chamada: float = 20.0):
        self.relogio = relogio
        self.segundos_por_chamada = segundos_por_chamada
        self.guardadas: Dict[str, Any] = {}
        self.rede: Counter = Counter()

    def get_json(self, url: str, **_opcoes: Any) -> Any:
        if url in self.guardadas:
            return self.guardadas[url]
        self.relogio.valor += self.segundos_por_chamada
        self.rede[url] += 1
        resposta = types.SimpleNamespace(url=url, dados=[], status=200, sha256="0" * 64, observed_at=comum.agora_utc())
        self.guardadas[url] = resposta
        return resposta

    def estatisticas(self) -> Dict[str, Any]:
        return {}

    def hosts_parados(self) -> List[str]:
        return []

    def hosts_usados(self) -> List[str]:
        return []


class ClienteRegistrador:
    def __init__(self, dados: Any):
        self.dados = dados
        self.pedidos: List[Dict[str, Any]] = []

    def get_json(self, url: str, **opcoes: Any) -> Any:
        self.pedidos.append({"url": url, "cache": opcoes.get("cache", True)})
        return types.SimpleNamespace(url=url, dados=self.dados, status=200, sha256="0" * 64, observed_at=comum.agora_utc())


class BaseCorrecao(BaseDescoberta):
    def rodar_modulos(self, modulos: Dict[str, Any], *argv: str, fixtures: Optional[Path] = None, **opcoes: Any):
        argumentos = list(argv) + ["--offline", "--fixtures", str(fixtures or self.fixtures_vazias)]
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = descobrir.main(argumentos, dependencias=modulos, **opcoes)
        return codigo, saida.getvalue()

    def linha_de(self, run_id: str, chave: str) -> Dict[str, Any]:
        return [linha for linha in self.candidatos(run_id) if linha.get("asset_key") == chave][0]

    def fotos(self) -> List[Dict[str, Any]]:
        caminho = descobrir.caminho_fotos()
        return [json.loads(linha) for linha in caminho.read_text(encoding="utf-8").splitlines() if linha.strip()]


class TesteRunRetomadaDiasDepois(BaseCorrecao):
    def test_cooldown_de_lista_conta_a_partir_da_exibicao_real(self):
        cenario = CenarioFalso(tokens_padrao())
        self.definir_agora("2026-12-20T00:00:00Z")
        self.assertEqual(self.rodar(cenario, "coletar", como_run_real=True)[0], 0)
        run_a = self.ultima_run()
        self.definir_agora("2026-12-20T23:00:00Z")
        codigo, saida = self.rodar(cenario, "tudo", "--run-id", run_a, como_run_real=True)
        self.assertEqual(codigo, 0, saida)
        self.definir_agora("2026-12-27T11:00:00Z")
        codigo, saida = self.rodar(cenario, "tudo", como_run_real=True)
        self.assertEqual(codigo, 0, saida)
        self.assertIn("COOLDOWN", saida)
        self.assertIn("2026-12-20T23:00:00Z", saida)
        inicios = [registro for registro in self.execucoes() if registro.get("tipo") == "inicio"]
        self.assertEqual([registro["run_id"] for registro in inicios], [run_a])
        cooldown = [registro for registro in self.execucoes() if registro.get("tipo") == "cooldown"][0]
        self.assertEqual(cooldown["dias_desde_anterior"], 6.5)

    def test_cooldown_de_ativo_conta_a_partir_da_exibicao_real(self):
        cenario = CenarioFalso(tokens_padrao())
        alfa = cenario.tokens[0]["asset_key"]
        protocolo = self.protocolo_modificado(cooldown__ativo_dias=5)
        self.definir_agora("2027-01-19T00:00:00Z")
        self.assertEqual(self.rodar(cenario, "coletar", como_run_real=True, caminho_protocolo=protocolo)[0], 0)
        run_a = self.ultima_run()
        self.definir_agora("2027-01-19T23:00:00Z")
        codigo, saida = self.rodar(cenario, "tudo", "--run-id", run_a, como_run_real=True, caminho_protocolo=protocolo)
        self.assertEqual(codigo, 0, saida)
        self.assertEqual(self.linha_de(run_a, alfa)["estagio_final"], "MOSTRADO:1")
        self.definir_agora("2027-01-24T11:00:00Z")
        codigo, saida = self.rodar(cenario, "tudo", "--forcar", como_run_real=True, caminho_protocolo=protocolo)
        self.assertEqual(codigo, 0, saida)
        run_b = self.ultima_run()
        self.assertNotEqual(run_a, run_b)
        linha = self.linha_de(run_b, alfa)
        self.assertEqual(linha["nivel"], self.linha_de(run_a, alfa)["nivel"])
        self.assertEqual(linha["estagio_final"], "APROVADO_NAO_EXIBIDO")
        self.assertTrue(linha["motivo_nao_exibido"].startswith("cooldown_de_ativo"))
        self.assertNotIn(f"## 1. {alfa}", saida)

    def test_foto_de_liquidez_usa_a_data_da_observacao(self):
        chave = comum.asset_key("arbitrum", endereco_de(0xA1))
        descobrir.gravar_fotos(
            "20261207T120000Z-abcdef12",
            "2026-12-07T12:00:00Z",
            [{"asset_key": chave, "observed_at": "2026-12-20T09:30:00Z", "liquidez_soma_usd": comum.valor(1000.0, "https://api.dexscreener.com/x", AGORA_PADRAO)}],
        )
        self.assertEqual(self.fotos()[0]["data"], "2026-12-20")
        descobrir.gravar_fotos("20261208T120000Z-abcdef12", "2026-12-08T12:00:00Z", [{"asset_key": chave, "liquidez_soma_usd": 5.0}])
        self.assertEqual(self.fotos()[1]["data"], "2026-12-08")


class TesteRetomadaDoUniversoDepoisDeQueda(BaseCorrecao):
    def _cair_depois_do_registro(self, cenario: CenarioFalso) -> str:
        self.assertEqual(self.rodar(cenario, "coletar")[0], 0)
        run_id = self.ultima_run()
        original = cadeia.acrescentar

        def acrescentar_e_cair(caminho, registro):
            resultado = original(caminho, registro)
            if registro.get("tipo") == "estagio" and registro.get("estagio") == "universo":
                raise QuedaSimulada()
            return resultado

        with mock.patch.object(cadeia, "acrescentar", acrescentar_e_cair):
            with self.assertRaises(QuedaSimulada):
                self.rodar(cenario, "universo", "--run-id", run_id)
        self.assertEqual(descobrir.ler_estado(run_id)["estagios"]["universo"]["estado"], "pendente")
        self.assertIsNotNone(descobrir.registro_estagio(self.execucoes(), run_id, "universo"))
        return run_id

    def test_retomar_nao_refaz_u5_u6_nem_sobrescreve_o_u_t(self):
        cenario = CenarioFalso(tokens_padrao())
        run_id = self._cair_depois_do_registro(cenario)
        registrado = descobrir.registro_estagio(self.execucoes(), run_id, "universo")["u_t_sha256"]
        cenario.tokens[0]["liquidez"] = 123456.0
        codigo, saida = self.rodar(cenario, "universo", "--run-id", run_id)
        self.assertEqual(codigo, 0, saida)
        self.assertEqual(cenario.chamadas["filtrar_u5_u6"], 1)
        self.assertEqual(descobrir.ler_u_t(run_id)[0], registrado)
        self.assertEqual(descobrir.ler_estado(run_id)["estagios"]["universo"]["estado"], "concluido")
        self.assertFalse(descobrir.caminho_run(run_id, "universo.parcial.json").exists())
        self.assertIn("u_t 7", saida)
        codigo, saida = self.rodar(cenario, "tudo", "--run-id", run_id)
        self.assertEqual(codigo, 0, saida)
        self.assertEqual(descobrir.ler_estado(run_id)["status"], "concluida")
        self.assertTrue(verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())[0])

    def test_registro_sem_checkpoint_falha_fechado(self):
        cenario = CenarioFalso(tokens_padrao())
        run_id = self._cair_depois_do_registro(cenario)
        descobrir.caminho_run(run_id, "universo.json").unlink()
        codigo, saida = self.rodar(cenario, "universo", "--run-id", run_id)
        self.assertEqual(codigo, 1, saida)
        self.assertEqual(cenario.chamadas["filtrar_u5_u6"], 1)
        self.assertEqual(descobrir.ler_estado(run_id)["status"], "falhou")

    def test_u_t_trocado_entre_a_queda_e_a_retomada_falha_fechado(self):
        cenario = CenarioFalso(tokens_padrao())
        run_id = self._cair_depois_do_registro(cenario)
        _sha, membros = descobrir.ler_u_t(run_id)
        descobrir.gravar_u_t(run_id, membros[1:])
        codigo, saida = self.rodar(cenario, "universo", "--run-id", run_id)
        self.assertEqual(codigo, 1, saida)
        self.assertIn("u_t alterado", saida)
        self.assertEqual(descobrir.ler_estado(run_id)["status"], "falhou")


class TesteRunQueFalhaNaVerificacao(BaseCorrecao):
    def test_fim_falhou_sem_exibidos_e_descartar_nao_liga_a_run(self):
        cenario = CenarioFalso(tokens_padrao())
        alfa = cenario.tokens[0]["asset_key"]
        epsilon = cenario.tokens[4]["asset_key"]
        modulos = cenario.modulos()
        modulos["verificar_funil"] = types.SimpleNamespace(verificar=lambda run_id, sinal_rank_modulo=None: (False, ["falha simulada"]))
        codigo, saida = self.rodar_modulos(modulos, "tudo")
        self.assertEqual(codigo, 1, saida)
        self.assertNotIn("## 1.", saida)
        run_id = self.ultima_run()
        fim = [registro for registro in self.execucoes() if registro.get("tipo") == "fim"][0]
        self.assertEqual(fim["status"], "falhou")
        self.assertEqual(fim["exibidos"], [])
        self.assertEqual(fim["n_exibidos"], 0)
        self.assertEqual(fim["finalistas_nao_exibidos"], [alfa, epsilon])
        codigo, saida = self.rodar(cenario, "descartar", alfa, "risco_alto")
        self.assertEqual(codigo, 0, saida)
        self.assertIn("ativo não aparece como exibido em nenhuma run", saida)
        disposicao = [linha for linha in self.candidatos() if linha.get("tipo") == "disposicao"][0]
        self.assertIsNone(disposicao["run_id"])
        self.assertEqual(self.linha_de(run_id, alfa)["estagio_final"], "MOSTRADO:1")


class TesteArtefatosOrfaos(BaseCorrecao):
    def test_cadeias_apagadas_com_artefatos_no_disco_falham(self):
        cenario = CenarioFalso(tokens_padrao())
        self.assertEqual(self.rodar(cenario, "tudo")[0], 0)
        run_id = self.ultima_run()
        self.assertTrue(verificar_funil.verificar(sinal_rank_modulo=sinal_rank_correto())[0])
        for caminho in (descobrir.caminho_execucoes(), descobrir.caminho_candidatos()):
            caminho.unlink()
            cadeia.caminho_cabeca(caminho).unlink()
        ok, erros = verificar_funil.verificar(sinal_rank_modulo=sinal_rank_correto())
        self.assertFalse(ok)
        orfaos = [erro for erro in erros if "artefato órfão" in erro]
        self.assertEqual(len(orfaos), 1, erros)
        self.assertIn(run_id, orfaos[0])
        for trecho in (f"u_t/{run_id}.jsonl.gz", f"runs/{run_id}/", "fotos/liquidez.jsonl"):
            self.assertIn(trecho, orfaos[0])

    def test_verificacao_de_uma_run_nao_procura_orfaos(self):
        cenario = CenarioFalso(tokens_padrao())
        self.assertEqual(self.rodar(cenario, "tudo")[0], 0)
        run_id = self.ultima_run()
        orfa = "20261101T120000Z-abcdef12"
        descobrir.gravar_checkpoint(orfa, "estado.json", {"run_id": orfa})
        self.assertTrue(verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())[0])
        ok, erros = verificar_funil.verificar(sinal_rank_modulo=sinal_rank_correto())
        self.assertFalse(ok)
        self.assertTrue(any(orfa in erro and "artefato órfão" in erro for erro in erros), erros)


class TesteGateComTodosOsPares(BaseCorrecao):
    def _modulos_com_g1_real(self, cenario: CenarioFalso, contextos: List[Dict[str, Any]]) -> Dict[str, Any]:
        modulos = cenario.modulos()
        modulos["universo"].pares_completos = universo.pares_completos

        def executar_g1(cliente, contexto, orcamento):
            contextos.append(contexto)
            etapa = gate._etapa_g1(cliente, contexto, {}, orcamento)
            if etapa.vetos:
                veredito = "VETO"
            elif etapa.nao_verificado:
                veredito = "NAO_VERIFICADO"
            else:
                veredito = "APROVADO"
            return {
                "asset_key": contexto["asset_key"],
                "modo": "descobrir",
                "veredito": veredito,
                "vetos": list(etapa.vetos),
                "nao_verificado": list(etapa.nao_verificado),
                "rotulos": list(etapa.rotulos),
                "requer_explicacao": [],
                "etapas": {"G1": {"brutos": etapa.brutos}},
                "chamadas": {},
                "observed_at": AGORA_PADRAO,
            }

        modulos["gate"] = types.SimpleNamespace(contexto_de_membro=gate.contexto_de_membro, executar_gate=executar_g1)
        return modulos

    def test_gate_recebe_todos_os_pares_e_falha_do_token_pairs_vira_nao_verificado(self):
        tokens = tokens_padrao()
        alfa = tokens[0]
        par_unico = mercado.extrair_par(par_formato_real(alfa["endereco"], 0x5001, LIQUIDEZ_PARES_SINTETICOS[0]))
        alfa["extras"] = {"pares": [par_unico], "fdv": comum.valor(250000000.0, URL_MARKETS_1, AGORA_PADRAO)}
        cenario = CenarioFalso(tokens)
        contextos: List[Dict[str, Any]] = []
        modulos = self._modulos_com_g1_real(cenario, contextos)
        pares = [par_formato_real(alfa["endereco"], 0x5001 + indice, liquidez) for indice, liquidez in enumerate(LIQUIDEZ_PARES_SINTETICOS)]
        pares.append(par_formato_real(WETH_ARBITRUM, 0x5100, 9000000.0))
        fixtures = self.criar_fixtures(
            [
                resposta_fixture(url_token_pairs("arbitrum", alfa["endereco"]), pares),
                resposta_fixture(url_tokens("arbitrum", [alfa["endereco"]]), [pares[0]]),
            ]
        )
        for estagio in ("coletar", "universo", "sinal", "gate"):
            codigo, saida = self.rodar_modulos(modulos, estagio, fixtures=fixtures)
            self.assertEqual(codigo, 0, saida)
        run_id = self.ultima_run()
        gate_ck = descobrir.ler_checkpoint(run_id, "gate.json")
        resultado = gate_ck["resultados"][alfa["asset_key"]]
        self.assertNotIn("G_FDV_LIQ", resultado["vetos"])
        self.assertEqual(resultado["veredito"], "APROVADO")
        self.assertEqual(len(contextos), 1)
        self.assertEqual(len(contextos[0]["pares"]), 5)
        self.assertEqual(contextos[0]["fontes_mercado"]["source_url"], url_token_pairs("arbitrum", alfa["endereco"]))
        info = gate_ck["pares"][alfa["asset_key"]]
        self.assertEqual(info["n_pares"], 5)
        self.assertAlmostEqual(info["liquidez_soma_usd"], sum(LIQUIDEZ_PARES_SINTETICOS), delta=1.0)
        contexto_unico = dict(contextos[0], pares=[par_unico])
        self.assertIn("G_FDV_LIQ", gate._etapa_g1(None, contexto_unico, {}, {}).vetos)
        for chave in gate_ck["fila"]:
            if chave == alfa["asset_key"]:
                continue
            self.assertEqual(gate_ck["resultados"][chave]["veredito"], "NAO_VERIFICADO")
            self.assertEqual(gate_ck["resultados"][chave]["nao_verificado"], ["NV_LIQUIDEZ"])
            self.assertEqual(gate_ck["pares"][chave]["estado"], "falhou")
        registro = descobrir.registro_estagio(self.execucoes(), run_id, "gate")
        self.assertEqual(registro["contagens"]["pares_completos"], 1)
        self.assertEqual(registro["contagens"]["pares_indisponiveis"], len(gate_ck["fila"]) - 1)
        self.assertEqual(registro["hosts"]["api.dexscreener.com"]["chamadas"], 1)

    def test_fotos_de_definicoes_diferentes_nao_se_misturam(self):
        cenario = CenarioFalso(tokens_padrao())
        alfa = cenario.tokens[0]["asset_key"]
        modulos = cenario.modulos()
        original = modulos["universo"].pares_completos

        def triplicar(cliente, rede, endereco, protocolo, cache=True):
            obtido = original(cliente, rede, endereco, protocolo, cache=cache)
            return dict(obtido, liquidez_soma_usd=obtido["liquidez_soma_usd"] * 3)

        modulos["universo"].pares_completos = triplicar
        self.assertEqual(self.rodar_modulos(modulos, "tudo")[0], 0)
        run_a = self.ultima_run()
        definicoes = Counter((foto["run_id"], foto.get("definicao")) for foto in self.fotos() if foto["asset_key"] == alfa)
        self.assertEqual(definicoes, Counter({(run_a, "pares_u_t"): 1, (run_a, "todos_os_pares"): 1}))
        self.definir_agora("2026-12-15T12:00:00Z")
        cenario.contextos.clear()
        self.assertEqual(self.rodar_modulos(modulos, "tudo")[0], 0)
        contexto = [item for item in cenario.contextos if item["asset_key"] == alfa][0]
        self.assertEqual(contexto["fotos_liquidez"], [{"data": "2026-12-07", "liquidez_usd": 1500000.0}])

    def test_membros_de_u_t_sem_token_pairs_ficam_rotulados(self):
        resultado = montar_universo(self)
        alfa = membro_por_gecko(resultado["u56"]["membros"], "alfa-protocolo")
        fronteira = membro_por_gecko(resultado["u56"]["membros"], "fronteira")
        self.assertIn("pares_parciais_tokens_v1", alfa["rotulos"])
        self.assertNotIn("pares_parciais_tokens_v1", fronteira["rotulos"])


class TesteDrenagemSemHistoricoTodosOsPares(BaseCorrecao):
    def _duas_runs(self, liquidez_beta_na_run_b: float) -> Dict[str, Any]:
        cenario = CenarioFalso(tokens_padrao())
        cenario.tokens[1]["veredito"] = "APROVADO"
        protocolo_a = self.protocolo_modificado(gate__top_k=1, controles__k_pos=0)
        codigo, saida = self.rodar(cenario, "tudo", caminho_protocolo=protocolo_a)
        self.assertEqual(codigo, 0, saida)
        self.definir_agora("2026-12-15T12:00:00Z")
        cenario.tokens[1]["liquidez"] = liquidez_beta_na_run_b
        cenario.contextos.clear()
        protocolo_b = self.protocolo_modificado(gate__top_k=2, controles__k_pos=0)
        codigo, saida = self.rodar(cenario, "tudo", caminho_protocolo=protocolo_b)
        self.assertEqual(codigo, 0, saida)
        alfa = cenario.tokens[0]["asset_key"]
        beta = cenario.tokens[1]["asset_key"]
        contexto_beta = [item for item in cenario.contextos if item["asset_key"] == beta][0]
        self.assertEqual(contexto_beta["fotos_liquidez"], [])
        resultados = descobrir.ler_checkpoint(self.ultima_run(), "gate.json")["resultados"]
        return {"alfa": resultados[alfa], "beta": resultados[beta], "saida": saida}

    def test_membro_de_u_t_fora_do_gate_anterior_e_comparado_em_pares_u_t(self):
        obtido = self._duas_runs(100000.0)
        beta = obtido["beta"]
        self.assertEqual(beta["veredito"], "VETO")
        self.assertIn("G_DRENAGEM", beta["vetos"])
        self.assertIn(descobrir.ROTULO_DRENAGEM_PARES_U_T, beta["rotulos"])
        drenagem = beta["drenagem_pares_u_t"]
        self.assertEqual(drenagem["definicao"], "pares_u_t")
        self.assertEqual(drenagem["n_fotos_na_janela"], 1)
        self.assertEqual(drenagem["maximo_janela_usd"], 500000.0)
        self.assertEqual(drenagem["atual_usd"]["valor"], 100000.0)
        self.assertTrue(drenagem["atual_usd"]["source_url"].startswith("https://api.dexscreener.com/tokens/v1/"))
        self.assertAlmostEqual(drenagem["queda_pct"], 80.0, places=6)
        alfa = obtido["alfa"]
        self.assertNotIn("drenagem_pares_u_t", alfa)
        self.assertNotIn(descobrir.ROTULO_DRENAGEM_SEM_HISTORICO, alfa["rotulos"])
        self.assertNotIn(descobrir.ROTULO_DRENAGEM_PARES_U_T, alfa["rotulos"])

    def test_liquidez_estavel_em_pares_u_t_nao_veta_e_fica_rotulada(self):
        beta = self._duas_runs(500000.0)["beta"]
        self.assertEqual(beta["veredito"], "APROVADO")
        self.assertEqual(beta["vetos"], [])
        self.assertIn(descobrir.ROTULO_DRENAGEM_PARES_U_T, beta["rotulos"])
        self.assertAlmostEqual(beta["drenagem_pares_u_t"]["queda_pct"], 0.0, places=6)

    def test_sem_foto_em_nenhuma_definicao_vira_rotulo_e_lacuna_no_cartao(self):
        cenario = CenarioFalso(tokens_padrao())
        codigo, saida = self.rodar(cenario, "tudo")
        self.assertEqual(codigo, 0, saida)
        alfa = cenario.tokens[0]["asset_key"]
        resultado = descobrir.ler_checkpoint(self.ultima_run(), "gate.json")["resultados"][alfa]
        self.assertEqual(resultado["veredito"], "APROVADO")
        self.assertIn(descobrir.ROTULO_DRENAGEM_SEM_HISTORICO, resultado["rotulos"])
        self.assertEqual(resultado["drenagem_pares_u_t"]["n_fotos_na_janela"], 0)
        self.assertIsNone(resultado["drenagem_pares_u_t"]["queda_pct"])
        cartao = saida[saida.index(f"## 1. {alfa}") :]
        self.assertIn(descobrir.ROTULO_DRENAGEM_SEM_HISTORICO, cartao.split("\n## ")[0])
        self.assertIn("G_DRENAGEM não comparado", cartao.split("\n## ")[0])


class TesteReconfirmarComTodosOsPares(CasoComDados):
    def setUp(self) -> None:
        super().setUp()
        self.protocolo = protocolo_descoberta.carregar()[0]
        self.endereco = endereco_de(0xEA)
        self.url = url_token_pairs("arbitrum", self.endereco)

    def membro(self, liquidezes: List[float], definicao: Optional[str] = "todos_os_pares") -> Dict[str, Any]:
        pares = [mercado.extrair_par(par_formato_real(self.endereco, 0x7000 + indice, liquidez, h1=0.5)) for indice, liquidez in enumerate(liquidezes)]
        membro = {
            "asset_key": comum.asset_key("arbitrum", self.endereco),
            "rede": "arbitrum",
            "endereco": self.endereco,
            "pares": pares,
            "liquidez_soma_usd": comum.valor(sum(liquidezes), self.url, "2026-12-07T10:00:00Z"),
            "fontes": {"dexscreener": {"source_url": self.url, "observed_at": "2026-12-07T10:00:00Z"}},
            "observed_at": "2026-12-07T10:00:00Z",
        }
        if definicao is not None:
            membro["definicao_pares"] = definicao
        return membro

    def agora(self, liquidezes: List[float], numeros: Optional[List[int]] = None) -> List[Dict[str, Any]]:
        numeros = numeros or [0x7000 + indice for indice in range(len(liquidezes))]
        return [par_formato_real(self.endereco, numero, liquidez, h1=0.5) for numero, liquidez in zip(numeros, liquidezes)]

    def reconfirmar_com(self, respostas: List[Dict[str, Any]], membro: Dict[str, Any]) -> Dict[str, Any]:
        cliente = http_util.Cliente(offline=True, fixtures=self.criar_fixtures(respostas), hosts_permitidos=http_util.HOSTS_DESCOBERTA)
        return reconfirmar.reconfirmar(cliente, [membro], self.protocolo)[0]

    def test_mesmos_pares_antes_e_agora_ok_sem_cache(self):
        membro = self.membro(list(LIQUIDEZ_PARES_SINTETICOS))
        resultado = self.reconfirmar_com(
            [
                resposta_fixture(self.url, self.agora(list(LIQUIDEZ_PARES_SINTETICOS))),
                resposta_fixture(url_tokens("arbitrum", [self.endereco]), self.agora([LIQUIDEZ_PARES_SINTETICOS[0]])),
            ],
            membro,
        )
        self.assertEqual(resultado["status"], "OK", resultado)
        self.assertAlmostEqual(resultado["queda_pct"]["valor"], 0.0, places=6)
        self.assertEqual(resultado["liquidez_agora"]["source_url"], self.url)
        cliente = ClienteRegistrador(self.agora(list(LIQUIDEZ_PARES_SINTETICOS)))
        self.assertEqual(reconfirmar.reconfirmar(cliente, [membro], self.protocolo)[0]["status"], "OK")
        self.assertEqual(cliente.pedidos, [{"url": self.url, "cache": False}])

    def test_h1_ausente_mantem_ok_mas_o_motivo_diz_que_o_h1_nao_foi_checado(self):
        membro = self.membro(list(LIQUIDEZ_PARES_SINTETICOS))
        sem_h1 = [par_formato_real(self.endereco, 0x7000 + indice, liquidez) for indice, liquidez in enumerate(LIQUIDEZ_PARES_SINTETICOS)]
        resultado = self.reconfirmar_com([resposta_fixture(self.url, sem_h1)], membro)
        self.assertEqual(resultado["status"], "OK", resultado)
        self.assertEqual(resultado["motivo"], "liquidez reconfirmada; variação h1 sem dado")
        self.assertTrue(comum.eh_sem_dado(resultado["variacao_h1"]))
        com_h1 = self.reconfirmar_com([resposta_fixture(self.url, self.agora(list(LIQUIDEZ_PARES_SINTETICOS)))], membro)
        self.assertEqual(com_h1["motivo"], "liquidez reconfirmada")

    def test_maior_par_drenado_fica_retido(self):
        drenado = [LIQUIDEZ_PARES_SINTETICOS[0], 10000.0] + list(LIQUIDEZ_PARES_SINTETICOS[2:])
        resultado = self.reconfirmar_com([resposta_fixture(self.url, self.agora(drenado))], self.membro(list(LIQUIDEZ_PARES_SINTETICOS)))
        self.assertEqual(resultado["status"], "RETIDO_RECONFIRMACAO")
        self.assertGreater(resultado["queda_pct"]["valor"], 30.0)

    def test_troca_do_par_principal_nao_altera_o_resultado(self):
        membro = self.membro([900000.0, 300000.0])
        resultado = self.reconfirmar_com(
            [
                resposta_fixture(self.url, self.agora([300000.0, 900000.0])),
                resposta_fixture(url_tokens("arbitrum", [self.endereco]), self.agora([300000.0])),
            ],
            membro,
        )
        self.assertEqual(resultado["status"], "OK", resultado)
        self.assertAlmostEqual(resultado["queda_pct"]["valor"], 0.0, places=6)

    def test_par_que_sumiu_conta_como_zero(self):
        resultado = self.reconfirmar_com(
            [resposta_fixture(self.url, self.agora([300000.0], numeros=[0x7001]))], self.membro([900000.0, 300000.0])
        )
        self.assertEqual(resultado["status"], "RETIDO_RECONFIRMACAO")
        self.assertAlmostEqual(resultado["queda_pct"]["valor"], 75.0, places=4)

    def test_resposta_so_de_tokens_v1_nao_e_usada(self):
        resultado = self.reconfirmar_com(
            [resposta_fixture(url_tokens("arbitrum", [self.endereco]), self.agora(list(LIQUIDEZ_PARES_SINTETICOS)))],
            self.membro(list(LIQUIDEZ_PARES_SINTETICOS)),
        )
        self.assertEqual(resultado["status"], "NAO_VERIFICADO")
        self.assertTrue(comum.eh_sem_dado(resultado["liquidez_agora"]))

    def test_membro_sem_todos_os_pares_nao_e_comparado(self):
        cliente = ClienteRegistrador(self.agora(list(LIQUIDEZ_PARES_SINTETICOS)))
        resultado = reconfirmar.reconfirmar(cliente, [self.membro(list(LIQUIDEZ_PARES_SINTETICOS), definicao=None)], self.protocolo)[0]
        self.assertEqual(resultado["status"], "NAO_VERIFICADO")
        self.assertIn("todos os pares", resultado["motivo"])
        self.assertEqual(cliente.pedidos, [])


class TesteOrcamentoPorRequisicao(BaseCorrecao):
    def _rodar_lento(self, modulos: Dict[str, Any], cliente: ClienteLento, relogio: Relogio, *argv: str):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = descobrir.main(list(argv), dependencias=modulos, fabrica_cliente=lambda: cliente, relogio=relogio)
        return codigo, saida.getvalue()

    def test_coletar_para_antes_de_passar_do_orcamento_e_retoma_sem_repetir(self):
        cenario = CenarioFalso(tokens_padrao())
        modulos = cenario.modulos()

        def markets_em_30_paginas(cliente, protocolo, paginas_amostra_mcap_zero=0):
            for pagina in range(1, 31):
                cliente.get_json(URL_MARKETS_1[:-1] + str(pagina))
            return cenario.baixar_markets(cliente, protocolo, paginas_amostra_mcap_zero)

        modulos["universo"].baixar_markets = markets_em_30_paginas
        relogio = Relogio()
        cliente = ClienteLento(relogio)
        codigo, saida = self._rodar_lento(modulos, cliente, relogio, "coletar")
        self.assertEqual(codigo, 3, saida)
        self.assertLessEqual(relogio.valor, 470.0)
        run_id = self.ultima_run()
        self.assertIn(f"rode de novo: descobrir.py coletar --run-id {run_id}", saida)
        self.assertEqual(descobrir.ler_estado(run_id)["estagios"]["coletar"]["estado"], "parcial")
        codigo, saida = self._rodar_lento(modulos, cliente, relogio, "coletar", "--run-id", run_id)
        self.assertEqual(codigo, 0, saida)
        self.assertEqual(sum(cliente.rede.values()), 30)
        self.assertEqual(set(cliente.rede.values()), {1})
        self.assertEqual(descobrir.ler_estado(run_id)["estagios"]["coletar"]["estado"], "concluido")
        self.assertEqual(len(descobrir.ler_checkpoint(run_id, "coletar.json")["markets"]["moedas"]), len(cenario.tokens))

    def test_universo_para_antes_de_passar_do_orcamento(self):
        cenario = CenarioFalso(tokens_padrao())
        modulos = cenario.modulos()
        original = modulos["universo"].filtrar_u5_u6

        def u5_u6_em_30_lotes(cliente, candidatos, protocolo, ordem_referencia_usd=None):
            for lote in range(30):
                cliente.get_json(url_tokens("arbitrum", [endereco_de(lote + 1)]))
            return original(cliente, candidatos, protocolo, ordem_referencia_usd=ordem_referencia_usd)

        modulos["universo"].filtrar_u5_u6 = u5_u6_em_30_lotes
        relogio = Relogio()
        cliente = ClienteLento(relogio)
        self.assertEqual(self._rodar_lento(modulos, cliente, relogio, "coletar")[0], 0)
        run_id = self.ultima_run()
        codigo, saida = self._rodar_lento(modulos, cliente, relogio, "universo", "--run-id", run_id)
        self.assertEqual(codigo, 3, saida)
        self.assertFalse(descobrir.caminho_u_t(run_id).exists())
        codigo, saida = self._rodar_lento(modulos, cliente, relogio, "universo", "--run-id", run_id)
        self.assertEqual(codigo, 0, saida)
        self.assertEqual(set(cliente.rede.values()), {1})
        self.assertEqual(sum(cliente.rede.values()), 30)


if __name__ == "__main__":
    unittest.main()
