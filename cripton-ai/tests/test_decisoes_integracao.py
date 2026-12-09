from __future__ import annotations

import contextlib
import copy
import io
import unittest
from typing import Any, Dict, Tuple
from unittest import mock

from apoio import RAIZ_SKILL, CasoComDados
from test_descobrir import BaseDescoberta, CenarioFalso, tokens_padrao
from test_fichas import FICHA_ID
from test_ledger import CasoLivro

import cadeia
import desfechos
import ledger
import linguagem
import protocolo as modulo_protocolo
import revisar
import snapshot
import verificar_funil

ASSET_KEY = "arbitrum:0x" + "ab" * 20
SNAPSHOT_ANTECIPADO = "20270110T110000Z-arbitrum-1234abcd"
SNAPSHOT_AGENDADO = "20270308T090000Z-arbitrum-1234abcd"


class ClienteProibido:
    def __getattr__(self, nome: str) -> Any:
        raise AssertionError("o cliente de rede foi usado com o protocolo inválido")


def protocolo_alterado(secao: str, chave: str, valor: Any) -> Tuple[Dict[str, Any], str]:
    protocolo, sha = modulo_protocolo.carregar()
    alterado = copy.deepcopy(protocolo)
    alterado[secao][chave] = valor
    return alterado, sha


def listagem_dos_dados_reais() -> list:
    pasta = RAIZ_SKILL / "data"
    return sorted(str(caminho.relative_to(pasta)) for caminho in pasta.rglob("*")) if pasta.exists() else []


class TesteConfiguracaoNaPartidaDaDescoberta(BaseDescoberta):
    CASOS_INVALIDOS = (
        ("gate", "cannot_sell_all_ausente", "tolerar_como_lacuna", "cannot_sell_all_ausente"),
        ("gate", "lp_v2_sem_avaliacao", None, "lp_v2_sem_avaliacao"),
        ("gate", "protocolo_morto", "Deprecated_ou_deadfrom_em_todos_rugged_em_qualquer", "protocolo_morto"),
        ("gate", "liq_inflada_fracao_material", 0, "liq_inflada_fracao_material"),
        ("reconfirmacao", "h1_ausente", "ok_com_motivo", "reconfirmacao.h1_ausente"),
        ("desfechos", "morte_regra", "conservadora", "desfechos.morte_regra"),
        ("desfechos", "morte_leituras_min", 0, "desfechos.morte_leituras_min"),
    )

    def setUp(self) -> None:
        super().setUp()
        self.dados_reais_antes = listagem_dos_dados_reais()

    def tearDown(self) -> None:
        self.assertEqual(listagem_dos_dados_reais(), self.dados_reais_antes, "um teste escreveu na pasta data/ real")
        super().tearDown()

    def inicios(self) -> list:
        return [registro for registro in self.execucoes() if registro.get("tipo") == "inicio"]

    def test_chave_invalida_sai_com_dois_antes_de_abrir_run_em_cada_comando(self):
        for secao, chave, valor, trecho in self.CASOS_INVALIDOS:
            for comando in ("tudo", "coletar", "preparar"):
                with self.subTest(chave=f"{secao}.{chave}", comando=comando):
                    cenario = CenarioFalso(tokens_padrao())
                    caminho = self.protocolo_modificado(**{f"{secao}__{chave}": valor})
                    codigo, saida = self.rodar(cenario, comando, caminho_protocolo=caminho)
                    self.assertEqual(codigo, 2, saida)
                    self.assertIn(trecho, saida)
                    self.assertIn("nenhuma run foi aberta", saida)
                    self.assertEqual(self.inicios(), [])
                    self.assertEqual(cenario.chamadas["baixar_markets"], 0)
                    self.assertEqual(cenario.chamadas["executar_gate"], 0)
                    self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])

    def test_congelar_recusa_protocolo_mal_configurado_sem_registrar(self):
        cenario = CenarioFalso(tokens_padrao())
        caminho = self.protocolo_modificado(gate__lp_v2_sem_avaliacao="so_rotulo")
        codigo, saida = self.rodar(cenario, "congelar", caminho_protocolo=caminho)
        self.assertEqual(codigo, 2, saida)
        self.assertIn("lp_v2_sem_avaliacao", saida)
        self.assertEqual([registro for registro in self.execucoes() if registro.get("tipo") == "congelamento"], [])
        self.assertEqual(self.rodar(cenario, "congelar")[0], 4)

    def test_protocolo_atual_passa_em_todas_as_conferencias(self):
        protocolo = modulo_protocolo.carregar()[0]
        __import__("descobrir").conferir_configuracao_da_descoberta(protocolo)
        desfechos.conferir_parametros_de_desfechos(protocolo)


class TesteConfiguracaoNoSnapshot(BaseDescoberta):
    def test_coletar_recusa_protocolo_mal_configurado_antes_da_rede(self):
        casos = (
            ("cannot_sell_all_ausente", "tolerar"),
            ("lp_v2_sem_avaliacao", "nv_sempre"),
            ("protocolo_morto", "rugged_em_qualquer"),
            ("liq_inflada_fracao_material", 1.5),
        )
        for chave, valor in casos:
            with self.subTest(chave=chave):
                protocolo, _sha = protocolo_alterado("gate", chave, valor)
                with self.assertRaises(snapshot.ErroColeta) as contexto:
                    snapshot.coletar(ClienteProibido(), ASSET_KEY, protocolo=protocolo)
                self.assertEqual(contexto.exception.codigo, 2)
                self.assertIn(chave, str(contexto.exception))
                self.assertFalse((self.dados / "fichas").exists())

    def test_cli_sai_com_dois_com_protocolo_mal_configurado(self):
        alterado = protocolo_alterado("gate", "cannot_sell_all_ausente", "nv_sempre")
        saida = io.StringIO()
        with mock.patch.object(snapshot.modulo_protocolo, "carregar", return_value=alterado), contextlib.redirect_stdout(saida):
            codigo = snapshot.main(["coletar", ASSET_KEY, "--offline", "--fixtures", str(self.fixtures_vazias)])
        self.assertEqual(codigo, 2, saida.getvalue())
        self.assertIn("configuração inválida", saida.getvalue())
        self.assertFalse((self.dados / "fichas").exists())


class TesteRevisaoAntecipadaVisivelNaFila(CasoLivro):
    def revisar(self, *extras: str) -> tuple:
        return self.rodar(revisar, "registrar", FICHA_ID, "--desfecho", "liquidez estável", "--decisao-tomada", "mantive o acompanhamento", *extras)

    def saidas_da_fila(self) -> Dict[str, str]:
        saidas = {}
        for nome, modulo, argumentos in (("pendentes", revisar, ("pendentes",)), ("list-due", ledger, ("list-due",))):
            codigo, saida, erro = self.rodar(modulo, *argumentos, "--data", "2027-03-08")
            self.assertEqual(codigo, 0, erro)
            saidas[nome] = saida
        return saidas

    def test_fila_mostra_a_antecipada_e_some_depois_da_agendada(self):
        self.fluxo_completo()
        self.assertEqual(self.registrar()[0], 0)
        for saida in self.saidas_da_fila().values():
            self.assertIn(FICHA_ID, saida)
            self.assertNotIn("antecipada já registrada", saida)
        self.definir_agora("2027-01-10T12:00:00Z")
        self.gravar_snapshot(SNAPSHOT_ANTECIPADO, lambda dados: dados.__setitem__("as_of", "2027-01-10T11:00:00Z"))
        codigo, _saida, erro = self.revisar("--snapshot-novo", SNAPSHOT_ANTECIPADO, "--antecipada")
        self.assertEqual(codigo, 0, erro)
        seq_antecipada = self.registros()[-1]["seq"]
        for saida in self.saidas_da_fila().values():
            self.assertIn(FICHA_ID, saida)
            self.assertIn(f"revisão antecipada já registrada (seq {seq_antecipada}), não conta como a agendada", saida)
            self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
        self.definir_agora("2027-03-08T10:00:00Z")
        self.gravar_snapshot(SNAPSHOT_AGENDADO, lambda dados: dados.__setitem__("as_of", "2027-03-08T09:00:00Z"))
        codigo, _saida, erro = self.revisar("--snapshot-novo", SNAPSHOT_AGENDADO)
        self.assertEqual(codigo, 0, erro)
        for saida in self.saidas_da_fila().values():
            self.assertNotIn(FICHA_ID, saida)


class TesteVerificacaoDasMortesProvisorias(CasoComDados):
    def test_cadeia_das_mortes_provisorias_entra_na_verificacao(self):
        self.assertEqual([erro for erro in verificar_funil.verificar()[1] if "desfechos_provisorios" in erro], [])
        caminho = desfechos.caminho_provisorios()
        cadeia.acrescentar(caminho, {"tipo": "leitura_morte", "run_id": "20260831T120000Z-abcd1234", "dia_utc": "2026-12-01"})
        self.assertEqual([erro for erro in verificar_funil.verificar()[1] if "desfechos_provisorios" in erro], [])
        caminho.write_text(caminho.read_text(encoding="utf-8").replace("2026-12-01", "2026-12-02"), encoding="utf-8")
        ok, erros = verificar_funil.verificar()
        self.assertFalse(ok)
        self.assertTrue(any(erro.startswith("desfechos_provisorios.jsonl:") for erro in erros), erros)


if __name__ == "__main__":
    unittest.main()
