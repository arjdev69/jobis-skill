from __future__ import annotations

import contextlib
import io
import json
from typing import Any, Dict, List, Optional
from unittest import mock

from apoio import resposta_fixture

import cadeia
import comum
import desfechos
import http_util
import linguagem
from test_desfechos import CHAVE_C, CHAVE_D, ENDERECO_C, ENDERECO_D, PROTOCOLO_ATUAL, RUN_ID, SHA_PROTOCOLO_ATUAL, BaseDesfechos, url_dex

URL_C = url_dex("ethereum", ENDERECO_C)
URL_D = url_dex("ethereum", ENDERECO_D)
AS_OF_DA_RUN = "2026-08-31T12:00:00Z"
RUN_ID_NOVA = "20260930T120000Z-33334444"
AS_OF_DA_RUN_NOVA = "2026-09-30T12:00:00Z"
RUN_ID_SEM_COORTE = "20260731T120000Z-99998888"
CHAVE_INTERVALO = "morte_intervalo_min_horas"
TIPO_LEITURA_RECUSADA = "leitura_morte_recusada"


def protocolo_com(**alteracoes: Any) -> Dict[str, Any]:
    protocolo = json.loads(json.dumps(PROTOCOLO_ATUAL))
    protocolo["desfechos"].update(alteracoes)
    return protocolo


def secao_de_desfechos(**alteracoes: Any) -> Dict[str, Any]:
    secao = json.loads(json.dumps(PROTOCOLO_ATUAL["desfechos"]))
    secao.update({"morte_leituras_min": 2, "tolerancia_dias": 2, CHAVE_INTERVALO: 12})
    secao.update(alteracoes)
    return secao


def executar(argumentos: List[str]) -> tuple:
    saida, erro = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro):
        codigo = desfechos.main(argumentos)
    return codigo, saida.getvalue(), erro.getvalue()


class BaseIntervaloDeMorte(BaseDesfechos):
    def gravar_run_com_copia(self, secao: Optional[Dict[str, Any]], run_id: str = RUN_ID, as_of: str = AS_OF_DA_RUN, chave: str = CHAVE_C) -> None:
        caminho = desfechos.caminho_execucoes()
        inicio = {
            "tipo": "inicio",
            "run_id": run_id,
            "as_of_utc": as_of,
            "coorte": True,
            "protocolo_versao": PROTOCOLO_ATUAL["versao"],
            "protocolo_sha256": SHA_PROTOCOLO_ATUAL,
        }
        if secao is not None:
            inicio["parametros_desfechos"] = {"desfechos": secao, "gate": {"liq_razao_v2_max": PROTOCOLO_ATUAL["gate"]["liq_razao_v2_max"]}}
        cadeia.acrescentar(caminho, inicio)
        cadeia.acrescentar(
            caminho,
            {"tipo": "estagio", "estagio": "coletar", "run_id": run_id, "btc_usd": comum.valor(100000.0, "https://api.coingecko.com/api/v3/coins/markets", as_of)},
        )
        membros = [self.membro(chave, None, 0.0005)]
        sha_u_t = self.gravar_u_t(run_id, membros)
        cadeia.acrescentar(
            caminho,
            {"tipo": "estagio", "estagio": "universo", "run_id": run_id, "protocolo_sha256": SHA_PROTOCOLO_ATUAL, "u_t_sha256": sha_u_t, "n_membros": len(membros)},
        )
        cadeia.acrescentar(caminho, {"tipo": "fim", "run_id": run_id, "exibidos": 0})

    def ler_em(self, instante: str) -> Dict[str, Any]:
        self.definir_agora(instante)
        return desfechos.coletar(self.cliente([resposta_fixture(URL_C, [])]), comum.hoje_utc())

    def provisorias(self) -> List[Dict[str, Any]]:
        return cadeia.ler(desfechos.caminho_provisorios())

    def observacoes_provisorias(self) -> List[str]:
        return [registro["observed_at"] for registro in self.provisorias() if registro["tipo"] == desfechos.TIPO_LEITURA_MORTE]

    def recusadas(self) -> List[Dict[str, Any]]:
        return [registro for registro in self.provisorias() if registro["tipo"] == TIPO_LEITURA_RECUSADA]

    def observacoes_recusadas(self) -> List[str]:
        return [registro["observed_at"] for registro in self.recusadas()]

    def gravar_provisoria(self, run_id: str, observed_at: str, chave: str = CHAVE_C) -> None:
        cadeia.acrescentar(
            desfechos.caminho_provisorios(),
            {
                "tipo": desfechos.TIPO_LEITURA_MORTE,
                "run_id": run_id,
                "asset_key": chave,
                "horizonte_meses": 3,
                "data_alvo": "2026-11-30",
                "dia_utc": observed_at[:10],
                "observed_at": observed_at,
                "source_url": URL_C,
                "motivo": "sem par negociavel no DEX Screener",
            },
        )

    def linha_c(self) -> Dict[str, Any]:
        return self.por_chave(CHAVE_C)

    def assert_provisoria_sem_linha(self, resumo: Dict[str, Any]) -> None:
        self.assertEqual((resumo["morto"], resumo["provisorias"], resumo["gravadas"]), (0, 1, 0), resumo)
        self.assertEqual(self.linhas_desfechos(), [])

    def assert_morte_com(self, resumo: Dict[str, Any], observacoes: List[str], intervalo_texto: str) -> Dict[str, Any]:
        self.assertEqual((resumo["morto"], resumo["provisorias"]), (1, 0), resumo)
        linha = self.linha_c()
        self.assertEqual(linha["estado"], "morto")
        self.assertEqual([leitura["observed_at"] for leitura in linha["leituras_morte"]], observacoes)
        self.assertEqual([citacao["observed_at"] for citacao in linha["retorno_liquido_vs_btc"]["leituras"]], observacoes)
        self.assertEqual(linha["retorno_liquido_vs_btc"]["valor"], -1.0)
        self.assertEqual(linha["data_efetiva"], observacoes[-1][:10])
        self.assertIn(f"intervalo mínimo de {intervalo_texto}", linha["motivo"])
        self.assertIn("morte confirmada", linha["motivo"])
        self.assertEqual(linguagem.ocorrencias_proibidas(linha["motivo"]), [])
        return linha


class TesteIntervaloMinimoComProtocoloDoArquivo(BaseIntervaloDeMorte):
    def setUp(self) -> None:
        super().setUp()
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])

    def test_protocolo_vigente_exige_doze_horas(self):
        self.assertEqual(PROTOCOLO_ATUAL["desfechos"][CHAVE_INTERVALO], 12)

    def test_23h59_e_00h01_utc_nao_confirmam_e_a_janela_fecha_sem_dado(self):
        self.assertEqual(self.ler_em("2026-11-30T23:59:00Z")["provisorias"], 1)
        self.assert_provisoria_sem_linha(self.ler_em("2026-12-01T00:01:00Z"))
        self.assertEqual(self.observacoes_provisorias(), ["2026-11-30T23:59:00Z"])
        self.definir_agora("2026-12-03T12:00:00Z")
        resumo = desfechos.coletar(self.cliente([]), comum.hoje_utc())
        self.assertEqual((resumo["sem_dado"], resumo["morto"]), (1, 0), resumo)
        linha = self.linha_c()
        self.assertEqual(linha["estado"], "sem_dado")
        self.assertIn("morte não confirmada dentro da tolerância", linha["motivo"])
        self.assertIn("intervalo mínimo de 12 h", linha["motivo"])
        self.assertIn("2026-11-30T23:59:00Z", linha["motivo"])
        self.assertIn("2026-12-02", linha["motivo"])
        self.assertIsNone(linha["retorno_liquido_vs_btc"]["valor"])
        self.assertEqual(linguagem.ocorrencias_proibidas(linha["motivo"]), [])

    def test_exatamente_doze_horas_confirma(self):
        self.assertEqual(self.ler_em("2026-11-30T20:00:00Z")["provisorias"], 1)
        resumo = self.ler_em("2026-12-01T08:00:00Z")
        self.assert_morte_com(resumo, ["2026-11-30T20:00:00Z", "2026-12-01T08:00:00Z"], "12 h")
        self.assertTrue(cadeia.verificar(desfechos.caminho_desfechos())[0])

    def test_onze_horas_e_59_minutos_nao_confirmam(self):
        self.assertEqual(self.ler_em("2026-11-30T20:00:00Z")["provisorias"], 1)
        self.assert_provisoria_sem_linha(self.ler_em("2026-12-01T07:59:00Z"))
        self.assertEqual(self.observacoes_provisorias(), ["2026-11-30T20:00:00Z"])

    def test_depois_de_11h59_a_leitura_de_12h_no_mesmo_dia_confirma(self):
        self.ler_em("2026-11-30T20:00:00Z")
        self.ler_em("2026-12-01T07:59:00Z")
        resumo = self.ler_em("2026-12-01T08:00:00Z")
        self.assert_morte_com(resumo, ["2026-11-30T20:00:00Z", "2026-12-01T08:00:00Z"], "12 h")

    def test_tres_leituras_confirmam_com_a_primeira_e_a_terceira(self):
        self.assertEqual(self.ler_em("2026-11-30T23:00:00Z")["provisorias"], 1)
        self.assert_provisoria_sem_linha(self.ler_em("2026-12-01T01:00:00Z"))
        resumo = self.ler_em("2026-12-01T13:00:00Z")
        self.assert_morte_com(resumo, ["2026-11-30T23:00:00Z", "2026-12-01T13:00:00Z"], "12 h")

    def test_doze_horas_no_mesmo_dia_utc_nao_confirmam(self):
        self.assertEqual(self.ler_em("2026-11-30T00:30:00Z")["provisorias"], 1)
        self.assert_provisoria_sem_linha(self.ler_em("2026-11-30T12:30:00Z"))
        self.assertEqual(self.observacoes_provisorias(), ["2026-11-30T00:30:00Z"])
        self.assertEqual(self.recusadas(), [])

    def test_mesma_resposta_lida_de_novo_nao_duplica_a_leitura_provisoria(self):
        self.ler_em("2026-11-30T20:00:00Z")
        self.assert_provisoria_sem_linha(self.ler_em("2026-11-30T20:00:00Z"))
        self.assertEqual(self.observacoes_provisorias(), ["2026-11-30T20:00:00Z"])
        self.assertEqual(self.recusadas(), [])

    def test_leitura_recusada_pelo_intervalo_fica_registrada_e_citada_na_linha(self):
        self.ler_em("2026-11-30T23:59:00Z")
        self.definir_agora("2026-12-01T00:01:00Z")
        pasta = self.criar_fixtures([resposta_fixture(URL_C, [])])
        codigo, saida, erro = executar(["coletar", "--offline", "--fixtures", str(pasta)])
        self.assertEqual(codigo, 0, (saida, erro))
        self.assertIn("leituras de morte recusadas pelo intervalo mínimo nesta coleta: 1", saida)
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
        self.assertEqual(self.linhas_desfechos(), [])
        self.assertEqual(self.observacoes_provisorias(), ["2026-11-30T23:59:00Z"])
        self.assertEqual(self.observacoes_recusadas(), ["2026-12-01T00:01:00Z"])
        recusada = self.recusadas()[0]
        self.assertEqual((recusada["run_id"], recusada["asset_key"], recusada["horizonte_meses"]), (RUN_ID, CHAVE_C, 3))
        self.assertEqual(recusada["protocolo_sha256"], SHA_PROTOCOLO_ATUAL)
        self.assertEqual(recusada["source_url"], URL_C)
        self.assertEqual(recusada["dia_utc"], "2026-12-01")
        self.assertIn("a 0 h 02 min 00 s da leitura usada em 2026-11-30T23:59:00Z", recusada["motivo_recusa"])
        self.assertIn("em outro dia UTC, abaixo do intervalo mínimo de 12 h", recusada["motivo_recusa"])
        self.assertEqual(self.ler_em("2026-12-01T00:01:00Z")["recusadas_pelo_intervalo"], 0)
        self.assertEqual(self.observacoes_recusadas(), ["2026-12-01T00:01:00Z"])
        self.assertTrue(cadeia.verificar(desfechos.caminho_provisorios())[0])
        self.definir_agora("2026-12-03T12:00:00Z")
        resumo = desfechos.coletar(self.cliente([]), comum.hoje_utc())
        self.assertEqual((resumo["sem_dado"], resumo["morto"]), (1, 0), resumo)
        linha = self.linha_c()
        self.assertEqual(linha["estado"], "sem_dado")
        self.assertIn("leitura(s) de morte em 2026-11-30T23:59:00Z", linha["motivo"])
        self.assertIn("leitura(s) de morte recusada(s) pelo intervalo mínimo: 2026-12-01T00:01:00Z (a 0 h 02 min 00 s", linha["motivo"])
        self.assertEqual([leitura["observed_at"] for leitura in linha["leituras_morte_provisorias"]], ["2026-11-30T23:59:00Z"])
        self.assertEqual([leitura["observed_at"] for leitura in linha["leituras_morte_recusadas"]], ["2026-12-01T00:01:00Z"])
        self.assertIn("abaixo do intervalo mínimo de 12 h", linha["leituras_morte_recusadas"][0]["motivo_recusa"])
        self.assertEqual(linguagem.ocorrencias_proibidas(linha["motivo"]), [])

    def test_sem_leitura_recusada_a_linha_nao_cita_recusa(self):
        self.ler_em("2026-11-30T23:59:00Z")
        self.definir_agora("2026-12-03T12:00:00Z")
        desfechos.coletar(self.cliente([]), comum.hoje_utc())
        linha = self.linha_c()
        self.assertEqual(linha["estado"], "sem_dado")
        self.assertNotIn("recusada", linha["motivo"])
        self.assertNotIn("leituras_morte_recusadas", linha)
        self.assertEqual(self.recusadas(), [])

    def test_morte_confirmada_depois_de_leitura_recusada_cita_as_duas_listas(self):
        self.ler_em("2026-11-30T20:00:00Z")
        self.assertEqual(self.ler_em("2026-12-01T07:59:00Z")["recusadas_pelo_intervalo"], 1)
        resumo = self.ler_em("2026-12-01T08:00:00Z")
        linha = self.assert_morte_com(resumo, ["2026-11-30T20:00:00Z", "2026-12-01T08:00:00Z"], "12 h")
        self.assertEqual([leitura["observed_at"] for leitura in linha["leituras_morte_recusadas"]], ["2026-12-01T07:59:00Z"])
        self.assertIn("a 11 h 59 min 00 s da leitura usada em 2026-11-30T20:00:00Z", linha["leituras_morte_recusadas"][0]["motivo_recusa"])

    def test_saidas_da_leitura_provisoria_citam_o_intervalo(self):
        self.definir_agora("2026-11-30T20:00:00Z")
        pasta = self.criar_fixtures([resposta_fixture(URL_C, [])])
        codigo, saida, erro = executar(["coletar", "--offline", "--fixtures", str(pasta)])
        self.assertEqual(codigo, 0, (saida, erro))
        self.assertIn("outro dia UTC", saida)
        self.assertIn("intervalo mínimo de 12 h", saida)
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
        texto = desfechos.texto_do_resumo(desfechos.resumir("2026-12-01"))
        self.assertIn("mortes provisórias aguardando leitura em outro dia UTC, com o intervalo mínimo", texto)
        self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])


class TesteVarreduraDasLeituras(BaseIntervaloDeMorte):
    def test_leitura_sem_observed_at_interpretavel_ou_fora_da_janela_nao_conta(self):
        candidatas = [
            {"observed_at": "2026-11-30T08:00:00Z"},
            {"observed_at": None},
            {"observed_at": "2026-12-01"},
            {"observed_at": "2026-12-01T20:00:00+00:00"},
            {"observed_at": "lixo"},
            {},
            {"observed_at": "2026-12-03T09:00:00Z"},
        ]
        alvo = desfechos._data("2026-11-30")
        self.assertEqual(desfechos._varredura_de_morte(candidatas, alvo, 2, 12.0), ([0], {}))
        validas = candidatas + [{"observed_at": "2026-12-01T20:00:00Z"}]
        self.assertEqual(desfechos._varredura_de_morte(validas, alvo, 2, 12.0), ([0, len(validas) - 1], {}))

    def test_doze_horas_no_mesmo_dia_utc_nao_contam(self):
        candidatas = [{"observed_at": "2026-11-30T00:30:00Z"}, {"observed_at": "2026-11-30T12:30:00Z"}, {"observed_at": "2026-11-30T23:59:59Z"}]
        self.assertEqual(desfechos._varredura_de_morte(candidatas, desfechos._data("2026-11-30"), 2, 12.0), ([0], {}))

    def test_varredura_gulosa_em_ordem_de_observed_at(self):
        candidatas = [
            {"observed_at": "2026-12-01T13:00:00Z"},
            {"observed_at": "2026-12-01T01:00:00Z"},
            {"observed_at": "2026-11-30T23:00:00Z"},
            {"observed_at": "2026-12-02T00:30:00Z"},
        ]
        posicoes, recusadas = desfechos._varredura_de_morte(candidatas, desfechos._data("2026-11-30"), 2, 12.0)
        self.assertEqual(posicoes, [2, 0])
        self.assertEqual(sorted(recusadas), [1, 3])
        self.assertIn("a 2 h 00 min 00 s da leitura usada em 2026-11-30T23:00:00Z", recusadas[1])
        self.assertIn("a 11 h 30 min 00 s da leitura usada em 2026-12-01T13:00:00Z", recusadas[3])

    def test_leitura_do_mesmo_dia_util_para_a_varredura_e_gravada_e_confirma_depois(self):
        self.gravar_run_com_copia(secao_de_desfechos(morte_leituras_min=3))
        self.ler_em("2026-11-30T23:00:00Z")
        self.assert_provisoria_sem_linha(self.ler_em("2026-12-01T01:00:00Z"))
        self.assert_provisoria_sem_linha(self.ler_em("2026-12-01T13:00:00Z"))
        self.assertEqual(self.observacoes_provisorias(), ["2026-11-30T23:00:00Z", "2026-12-01T13:00:00Z"])
        self.assertEqual(self.observacoes_recusadas(), ["2026-12-01T01:00:00Z"])
        resumo = self.ler_em("2026-12-02T02:00:00Z")
        self.assert_morte_com(resumo, ["2026-11-30T23:00:00Z", "2026-12-01T13:00:00Z", "2026-12-02T02:00:00Z"], "12 h")


class TesteConfiguracaoDoIntervalo(BaseIntervaloDeMorte):
    def assert_recusado(self, protocolo: Dict[str, Any], trecho: str) -> str:
        with self.assertRaises(http_util.ErroConfiguracao) as contexto:
            desfechos.conferir_parametros_de_desfechos(protocolo)
        mensagem = str(contexto.exception)
        self.assertIn(trecho, mensagem)
        self.assertIn(f"desfechos.{CHAVE_INTERVALO}", mensagem)
        return mensagem

    def test_chave_ausente_ou_invalida_e_recusada(self):
        sem_chave = protocolo_com()
        del sem_chave["desfechos"][CHAVE_INTERVALO]
        self.assertIn("encontrado ausente", self.assert_recusado(sem_chave, "deve ser número maior que 0"))
        for invalido in (None, 0, 0.0, -1, -0.5, True, False, "12", [12], {"valor": 12}, float("nan"), float("inf"), float("-inf"), 10**400):
            with self.subTest(invalido=invalido):
                self.assert_recusado(protocolo_com(**{CHAVE_INTERVALO: invalido}), "deve ser número maior que 0")

    def test_valores_validos_sao_aceitos(self):
        for valido in (12, 12.0, 0.5, 1, 71.99):
            with self.subTest(valido=valido):
                desfechos.conferir_parametros_de_desfechos(protocolo_com(**{CHAVE_INTERVALO: valido}))

    def test_configuracao_que_a_janela_nao_comporta_e_recusada(self):
        inviaveis = (
            {"morte_leituras_min": 2, "tolerancia_dias": 2, CHAVE_INTERVALO: 72},
            {"morte_leituras_min": 3, "tolerancia_dias": 2, CHAVE_INTERVALO: 36},
            {"morte_leituras_min": 2, "tolerancia_dias": 1, CHAVE_INTERVALO: 48},
        )
        for alteracao in inviaveis:
            with self.subTest(alteracao=alteracao):
                mensagem = self.assert_recusado(protocolo_com(**alteracao), "nenhuma morte poderia ser confirmada")
                self.assertIn("menos 1 s", mensagem)
                self.assertIn(f"desfechos.tolerancia_dias = {alteracao['tolerancia_dias']}", mensagem)
        viaveis = (
            {"morte_leituras_min": 2, "tolerancia_dias": 2, CHAVE_INTERVALO: 71.99},
            {"morte_leituras_min": 3, "tolerancia_dias": 2, CHAVE_INTERVALO: 35.5},
            {"morte_leituras_min": 2, "tolerancia_dias": 1, CHAVE_INTERVALO: 47.99},
            {"morte_leituras_min": 1, "tolerancia_dias": 0, CHAVE_INTERVALO: 1000},
        )
        for alteracao in viaveis:
            with self.subTest(alteracao=alteracao):
                desfechos.conferir_parametros_de_desfechos(protocolo_com(**alteracao))

    def test_cli_sai_com_dois_sem_gravar_com_protocolo_inviavel_ou_sem_a_chave(self):
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])
        self.definir_agora("2026-11-30T20:00:00Z")
        pasta = self.criar_fixtures([resposta_fixture(URL_C, [])])
        sem_chave = protocolo_com()
        del sem_chave["desfechos"][CHAVE_INTERVALO]
        for protocolo in (sem_chave, protocolo_com(**{CHAVE_INTERVALO: 72})):
            with mock.patch.object(desfechos.modulo_protocolo, "carregar", return_value=(protocolo, SHA_PROTOCOLO_ATUAL)):
                for comando in (["coletar", "--offline", "--fixtures", str(pasta)], ["pendentes"], ["resumo"]):
                    with self.subTest(comando=comando[0], chave=protocolo["desfechos"].get(CHAVE_INTERVALO)):
                        codigo, saida, erro = executar(comando)
                        self.assertEqual(codigo, 2, saida + erro)
                        self.assertIn(f"desfechos.{CHAVE_INTERVALO}", erro)
        self.assertEqual(self.linhas_desfechos(), [])
        self.assertEqual(self.provisorias(), [])


class TesteCopiaDaCoorteSemAChave(BaseIntervaloDeMorte):
    def assert_coorte_bloqueada_pela_copia(self, trecho: str) -> str:
        self.definir_agora("2026-11-30T20:00:00Z")
        resumo = desfechos.coletar(self.cliente([resposta_fixture(URL_C, [])]), comum.hoje_utc())
        self.assertEqual(sorted(resumo["coortes_bloqueadas"]), [RUN_ID], resumo)
        self.assertEqual(resumo["coortes_com_copia_invalida"], resumo["coortes_bloqueadas"])
        self.assertEqual((resumo["bloqueadas"], resumo["provisorias"], resumo["gravadas"]), (1, 0, 0), resumo)
        mensagem = resumo["coortes_bloqueadas"][RUN_ID]
        self.assertIn(f"desfechos.{CHAVE_INTERVALO}", mensagem)
        self.assertIn(trecho, mensagem)
        self.assertIn("cópia parametros_desfechos do início da coorte inválida", mensagem)
        self.assertIn("não é completada nem corrigida pelo protocolo atual", mensagem)
        pasta = self.criar_fixtures([resposta_fixture(URL_C, [])])
        codigo, saida, erro = executar(["coletar", "--offline", "--fixtures", str(pasta)])
        self.assertEqual(codigo, 2, saida + erro)
        self.assertIn(f"falha: coorte {RUN_ID} não foi medida: ", erro)
        self.assertIn(f"desfechos.{CHAVE_INTERVALO}", erro)
        self.assertEqual(linguagem.ocorrencias_proibidas(saida + erro), [])
        self.assertEqual(self.linhas_desfechos(), [])
        self.assertEqual(self.provisorias(), [])
        return mensagem

    def test_copia_sem_a_chave_e_recusada_sem_completar_com_o_protocolo(self):
        secao = secao_de_desfechos()
        del secao[CHAVE_INTERVALO]
        self.gravar_run_com_copia(secao)
        self.assertIn("encontrado ausente", self.assert_coorte_bloqueada_pela_copia("deve ser número maior que 0"))

    def assert_copia_recusada(self, valor: Any, trecho: str) -> None:
        self.gravar_run_com_copia(secao_de_desfechos(**{CHAVE_INTERVALO: valor}))
        self.assert_coorte_bloqueada_pela_copia(trecho)

    def test_copia_com_a_chave_zero_e_recusada(self):
        self.assert_copia_recusada(0, "deve ser número maior que 0")

    def test_copia_com_a_chave_em_texto_e_recusada(self):
        self.assert_copia_recusada("12", "deve ser número maior que 0")

    def test_copia_com_intervalo_que_a_janela_nao_comporta_e_recusada(self):
        self.assert_copia_recusada(72, "nenhuma morte poderia ser confirmada")

    def test_intervalo_da_copia_vale_mesmo_diferente_do_protocolo(self):
        self.gravar_run_com_copia(secao_de_desfechos(**{CHAVE_INTERVALO: 30}))
        self.assertEqual(self.ler_em("2026-11-30T08:00:00Z")["provisorias"], 1)
        self.assert_provisoria_sem_linha(self.ler_em("2026-12-01T12:00:00Z"))
        resumo = self.ler_em("2026-12-02T14:00:00Z")
        linha = self.assert_morte_com(resumo, ["2026-11-30T08:00:00Z", "2026-12-02T14:00:00Z"], "30 h")
        self.assertEqual(linha["parametros_origem"], desfechos.ORIGEM_COPIA_NO_INICIO)


class TesteCopiaInvalidaBloqueiaSoASuaCoorte(BaseIntervaloDeMorte):
    def setUp(self) -> None:
        super().setUp()
        secao_antiga = secao_de_desfechos()
        del secao_antiga[CHAVE_INTERVALO]
        self.gravar_run_com_copia(secao_antiga)
        self.gravar_run_com_copia(secao_de_desfechos(), run_id=RUN_ID_NOVA, as_of=AS_OF_DA_RUN_NOVA, chave=CHAVE_D)

    def respostas(self) -> List[Dict[str, Any]]:
        return [resposta_fixture(URL_C, []), resposta_fixture(URL_D, [])]

    def test_coorte_valida_e_medida_e_a_da_copia_invalida_fica_bloqueada(self):
        self.definir_agora("2026-12-30T08:00:00Z")
        pasta = self.criar_fixtures(self.respostas())
        codigo, saida, erro = executar(["coletar", "--offline", "--fixtures", str(pasta), "--limite", "1"])
        self.assertEqual(codigo, 2, saida + erro)
        self.assertIn("provisórias 1", saida)
        self.assertIn(f"falha: coorte {RUN_ID} não foi medida: ", erro)
        self.assertIn(f"desfechos.{CHAVE_INTERVALO}", erro)
        self.assertNotIn(RUN_ID_NOVA, erro)
        self.assertEqual([(registro["run_id"], registro["observed_at"]) for registro in self.provisorias()], [(RUN_ID_NOVA, "2026-12-30T08:00:00Z")])
        self.definir_agora("2026-12-31T08:00:00Z")
        resumo = desfechos.coletar(self.cliente(self.respostas()), comum.hoje_utc())
        self.assertEqual(sorted(resumo["coortes_bloqueadas"]), [RUN_ID], resumo)
        self.assertEqual(sorted(resumo["coortes_com_copia_invalida"]), [RUN_ID], resumo)
        self.assertEqual(resumo["morto"], 1, resumo)
        self.assertEqual([(linha["run_id"], linha["asset_key"], linha["estado"]) for linha in self.linhas_desfechos()], [(RUN_ID_NOVA, CHAVE_D, "morto")])

    def test_resumo_nao_conta_a_coorte_bloqueada_como_janela_fechada(self):
        self.gravar_provisoria(RUN_ID, "2026-11-30T11:00:00Z")
        resumo = desfechos.resumir("2026-12-01")
        self.assertEqual(
            (resumo["mortes_provisorias"], resumo["mortes_provisorias_janela_fechada"], resumo.get("mortes_provisorias_coorte_bloqueada")),
            (0, 0, 1),
            resumo,
        )
        self.assertEqual(sorted(resumo.get("coortes_nao_medidas") or {}), [RUN_ID])
        texto = desfechos.texto_do_resumo(resumo)
        self.assertNotIn("a próxima coleta grava sem_dado", texto)
        self.assertIn(f"coorte {RUN_ID} não é medida pelo coletar", texto)
        self.assertIn(f"desfechos.{CHAVE_INTERVALO}", texto)
        self.assertIn("mortes provisórias de coorte que o coletar não mede: 1", texto)
        self.assertNotIn(RUN_ID_NOVA, texto)
        self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])
        codigo, saida, erro = executar(["resumo", "--data", "2026-12-01"])
        self.assertEqual(codigo, 0, saida + erro)
        self.assertIn(f"coorte {RUN_ID} não é medida pelo coletar", saida)


class TesteMortesProvisoriasSemMedicaoNoResumo(BaseIntervaloDeMorte):
    def test_chave_fora_dos_pendentes_nao_promete_sem_dado(self):
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])
        self.gravar_provisoria(RUN_ID, "2026-11-30T11:00:00Z")
        self.gravar_provisoria(RUN_ID_SEM_COORTE, "2026-11-30T11:00:00Z")
        self.gravar_provisoria(RUN_ID, "2026-11-30T11:00:00Z", chave=CHAVE_D)
        resumo = desfechos.resumir("2026-12-01")
        self.assertEqual(
            (resumo["mortes_provisorias"], resumo["mortes_provisorias_janela_fechada"], resumo.get("mortes_provisorias_fora_das_coortes")),
            (1, 0, 2),
            resumo,
        )
        self.assertEqual(resumo.get("mortes_provisorias_coorte_bloqueada"), 0)
        self.assertEqual(resumo.get("coortes_nao_medidas"), {})
        texto = desfechos.texto_do_resumo(resumo)
        self.assertNotIn("a próxima coleta grava sem_dado", texto)
        self.assertIn("mortes provisórias de chave fora dos pendentes das coortes concluídas: 2", texto)
        self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])
        fechada = desfechos.resumir("2026-12-10")
        self.assertEqual((fechada["mortes_provisorias_janela_fechada"], fechada["mortes_provisorias_fora_das_coortes"]), (1, 2), fechada)
