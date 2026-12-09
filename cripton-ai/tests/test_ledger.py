from __future__ import annotations

import json
import unittest

from test_fichas import FICHA_ID, CasoFichas

import cadeia
import comum
import contestar
import ficha
import ledger
import linguagem
import revisar
import validar_ficha

OUTRA_FICHA = "20261208T120000Z-arbitrum-1234abcd"
NOVO_SNAPSHOT = "20270301T120000Z-arbitrum-1234abcd"


class CasoLivro(CasoFichas):
    def livro(self):
        return self.dados / "ledger.jsonl"

    def registros(self):
        return cadeia.ler(self.livro())

    def registrar(self, ficha_id: str = FICHA_ID):
        return self.rodar(ledger, "registrar", ficha_id)


class TesteRegistrar(CasoLivro):
    def test_registrar_tese_congela_e_acrescenta(self):
        self.fluxo_completo()
        self.definir_agora("2026-12-08T14:00:00Z")
        codigo, saida, erro = self.registrar()
        self.assertEqual(codigo, 0, erro)
        congelada = self.dados / "fichas" / FICHA_ID / "congelada.json"
        self.assertTrue(congelada.exists())
        self.assertEqual(congelada.read_bytes(), (self.dados / "fichas" / FICHA_ID / "ficha.json").read_bytes())
        registros = self.registros()
        self.assertEqual(len(registros), 1)
        entrada = registros[0]
        for campo in (
            "tipo",
            "id",
            "created_at_utc",
            "asset_key",
            "status",
            "preco_t",
            "liquidez_t",
            "fdv_t",
            "evento_alvo",
            "moeda_referencia",
            "horizonte_meses",
            "p",
            "invalidacoes",
            "data_revisao",
            "versao_metodologia",
            "modelo",
            "contratese_em",
            "tese_em",
            "ficha_sha256",
            "origem_ideia",
            "decisao_investidor",
            "prev_hash",
            "hash",
        ):
            self.assertIn(campo, entrada)
        self.assertEqual(entrada["tipo"], "tese")
        self.assertEqual(entrada["ficha_sha256"], comum.sha256_arquivo(congelada))
        self.assertEqual(entrada["prev_hash"], comum.GENESIS)
        for campo in ("preco_t", "liquidez_t", "fdv_t"):
            self.assertTrue(entrada[campo]["source_url"])
            self.assertTrue(entrada[campo]["observed_at"])
        self.assertTrue(ficha.anterior(entrada["contratese_em"], entrada["tese_em"]))
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])

    def test_tese_sem_p_ou_decisao_da_codigo_4(self):
        self.fluxo_completo(com_decisao=False)
        codigo, _saida, erro = self.registrar()
        self.assertEqual(codigo, 4)
        self.assertIn("p", erro)
        self.assertFalse(self.livro().exists() and self.registros())
        self.assertFalse((self.dados / "fichas" / FICHA_ID / "congelada.json").exists())

    def test_rascunho_nao_entra_no_livro(self):
        self.fluxo_ate_tese()
        codigo, _saida, _erro = self.registrar()
        self.assertEqual(codigo, 5)
        self.assertFalse((self.dados / "fichas" / FICHA_ID / "congelada.json").exists())

    def test_sem_tese_e_nao_investigavel_tambem_entram(self):
        self.iniciar()
        codigo, _saida, erro = self.rodar(ficha, "status", FICHA_ID, "sem tese")
        self.assertEqual(codigo, 0, erro)
        codigo, _saida, erro = self.registrar()
        self.assertEqual(codigo, 0, erro)
        self.iniciar(OUTRA_FICHA)
        self.rodar(ficha, "status", OUTRA_FICHA, "não investigável")
        codigo, _saida, erro = self.registrar(OUTRA_FICHA)
        self.assertEqual(codigo, 0, erro)
        self.assertEqual([registro["status"] for registro in self.registros()], ["sem tese", "não investigável"])
        self.assertEqual(self.registros()[1]["prev_hash"], self.registros()[0]["hash"])

    def test_ficha_invalida_nao_entra(self):
        self.fluxo_completo()
        dados = self.ler_ficha()
        dados["impacto_fiscal"] = "calculado"
        self.gravar_ficha_bruta(dados)
        self.rodar(ficha, "render", FICHA_ID)
        codigo, _saida, erro = self.registrar()
        self.assertEqual(codigo, 1)
        self.assertIn("(g)", erro)
        self.assertFalse((self.dados / "fichas" / FICHA_ID / "congelada.json").exists())

    def test_registro_duplicado_e_edicao_depois_do_registro_recusados(self):
        self.fluxo_completo()
        self.assertEqual(self.registrar()[0], 0)
        self.assertEqual(self.registrar()[0], 5)
        codigo, _saida, _erro = self.definir("riscos", ["Novo risco depois do registro."])
        self.assertEqual(codigo, 5)
        codigo, _saida, _erro = self.rodar(ficha, "decisao", FICHA_ID, "--decisao", "x", "--motivo", "y", "--confianca", "alta")
        self.assertEqual(codigo, 5)
        codigo, _saida, _erro = self.rodar(contestar, "preparar", FICHA_ID)
        self.assertEqual(codigo, 5)
        self.assertEqual(len(self.registros()), 1)

    def test_livro_corrompido_bloqueia_registro(self):
        self.iniciar()
        self.rodar(ficha, "status", FICHA_ID, "sem tese")
        self.assertEqual(self.registrar()[0], 0)
        self.iniciar(OUTRA_FICHA)
        self.rodar(ficha, "status", OUTRA_FICHA, "sem tese")
        self.livro().write_text(self.livro().read_text(encoding="utf-8").replace("sem tese", "tese"), encoding="utf-8")
        codigo, _saida, _erro = self.registrar(OUTRA_FICHA)
        self.assertEqual(codigo, 1)
        self.assertFalse((self.dados / "fichas" / OUTRA_FICHA / "congelada.json").exists())


class TesteMaiorParV4(CasoLivro):
    ID_POOL_V4 = "0x" + "5d" * 31 + "e3"

    def test_ficha_com_maior_par_v4_passa_na_validacao_e_entra_no_livro(self):
        def par_v4(snapshot):
            snapshot["mercado"]["maior_par"]["endereco_par"] = self.ID_POOL_V4
            snapshot["mercado"]["maior_par"]["versao"] = "v4"

        self.iniciar(ajustar=par_v4)
        self.assertEqual(self.ler_ficha()["snapshot"]["maior_par"]["endereco_par"], self.ID_POOL_V4)
        self.assertNotIn(self.ID_POOL_V4, self.ler_md())
        self.assertIn(self.ID_POOL_V4[:12] + "…", self.ler_md())
        codigo, _saida, erro = self.rodar(ficha, "status", FICHA_ID, "não investigável")
        self.assertEqual(codigo, 0, erro)
        ok, falhas = validar_ficha.validar(FICHA_ID)
        self.assertTrue(ok, falhas)
        codigo, saida, erro = self.registrar()
        self.assertEqual(codigo, 0, saida + erro)
        self.assertEqual(len(self.registros()), 1)

    def test_hex64_em_texto_do_usuario_continua_acusado(self):
        self.assertTrue(validar_ficha.checar_segredos({"nota": self.ID_POOL_V4}, None))
        self.assertTrue(validar_ficha.checar_segredos({"snapshot": {"maior_par": {"endereco_par": "chave " + self.ID_POOL_V4}}}, None))
        self.assertEqual(validar_ficha.checar_segredos({"snapshot": {"maior_par": {"endereco_par": self.ID_POOL_V4}}}, None), [])
        self.assertEqual(validar_ficha.checar_segredos({"gate": {"brutos": {"dex": [{"par": self.ID_POOL_V4}]}}}, None), [])


class TesteVerify(CasoLivro):
    def preparar_livro(self):
        self.fluxo_completo()
        self.assertEqual(self.registrar()[0], 0)
        self.iniciar(OUTRA_FICHA)
        self.rodar(ficha, "status", OUTRA_FICHA, "sem tese")
        self.assertEqual(self.registrar(OUTRA_FICHA)[0], 0)

    def test_verify_livro_integro(self):
        self.preparar_livro()
        codigo, saida, erro = self.rodar(ledger, "verify")
        self.assertEqual(codigo, 0, saida + erro)

    def test_alterar_um_byte_do_livro_falha(self):
        self.preparar_livro()
        conteudo = bytearray(self.livro().read_bytes())
        posicao = conteudo.index(b'"status":"tese"') + len(b'"status":"')
        conteudo[posicao] = ord("T")
        self.livro().write_bytes(bytes(conteudo))
        codigo, saida, _erro = self.rodar(ledger, "verify")
        self.assertEqual(codigo, 1)
        self.assertIn("hash", saida)

    def test_remover_ultima_linha_falha(self):
        self.preparar_livro()
        linhas = self.livro().read_text(encoding="utf-8").splitlines(keepends=True)
        self.livro().write_text("".join(linhas[:-1]), encoding="utf-8")
        codigo, _saida, _erro = self.rodar(ledger, "verify")
        self.assertEqual(codigo, 1)

    def test_alterar_ficha_congelada_falha(self):
        self.preparar_livro()
        congelada = self.dados / "fichas" / FICHA_ID / "congelada.json"
        congelada.write_text(congelada.read_text(encoding="utf-8").replace("cripton-v0.1", "cripton-v9.9"), encoding="utf-8")
        codigo, saida, _erro = self.rodar(ledger, "verify")
        self.assertEqual(codigo, 1)
        self.assertIn("congelada", saida)

    def test_contratese_depois_da_tese_no_livro_falha(self):
        entrada = {
            "tipo": "tese",
            "id": FICHA_ID,
            "created_at_utc": "2026-12-07T12:00:00Z",
            "asset_key": "arbitrum:0x1234abcd00000000000000000000000000005678",
            "status": "tese",
            "contratese_em": "2026-12-07T12:30:00Z",
            "tese_em": "2026-12-07T12:10:00Z",
            "ficha_sha256": "",
        }
        cadeia.acrescentar(comum.caminho_dados("ledger.jsonl"), entrada)
        codigo, saida, _erro = self.rodar(ledger, "verify")
        self.assertEqual(codigo, 1)
        self.assertIn("contratese_em", saida)

    def test_livro_vazio_e_integro(self):
        codigo, _saida, _erro = self.rodar(ledger, "verify")
        self.assertEqual(codigo, 0)


class TesteVencidasECorrecoes(CasoLivro):
    def test_list_due_por_data_de_revisao(self):
        self.fluxo_completo()
        self.registrar()
        revisao = self.registros()[0]["data_revisao"]
        self.assertEqual(revisao, "2027-03-07")
        codigo, saida, _erro = self.rodar(ledger, "list-due", "--data", "2027-03-06")
        self.assertEqual(codigo, 0)
        self.assertNotIn(FICHA_ID, saida)
        codigo, saida, _erro = self.rodar(ledger, "list-due", "--data", "2027-03-07")
        self.assertIn(FICHA_ID, saida)
        codigo, _saida, _erro = self.rodar(ledger, "list-due", "--data", "07/03/2027")
        self.assertEqual(codigo, 2)

    def test_correcao_referencia_original_e_muda_data_efetiva(self):
        self.fluxo_completo()
        self.registrar()
        original = self.registros()[0]
        conteudo = {"motivo": "Revisão antecipada por desbloqueio de tokens.", "campos": {"data_revisao": "2027-01-15"}}
        codigo, _saida, erro = self.rodar(ledger, "corrigir", FICHA_ID, self.arquivo_entrada("correcao.json", conteudo))
        self.assertEqual(codigo, 0, erro)
        correcao = self.registros()[1]
        self.assertEqual(correcao["tipo"], "correcao")
        self.assertEqual(correcao["ref"], original["hash"])
        self.assertEqual(self.registros()[0], original)
        codigo, saida, _erro = self.rodar(ledger, "list-due", "--data", "2027-01-16")
        self.assertIn(FICHA_ID, saida)
        codigo, saida, erro = self.rodar(ledger, "verify")
        self.assertEqual(codigo, 0, saida + erro)

    def test_correcao_de_p_ou_status_recusada(self):
        self.fluxo_completo()
        self.registrar()
        for campos in ({"p": 0.9}, {"status": "sem tese"}, {"preco_t": 1}, {"campo_novo": 1}):
            conteudo = {"motivo": "Tentativa.", "campos": campos}
            codigo, _saida, _erro = self.rodar(ledger, "corrigir", FICHA_ID, self.arquivo_entrada("c.json", conteudo))
            self.assertEqual(codigo, 2, campos)
        self.assertEqual(len(self.registros()), 1)

    def test_corrigir_ficha_fora_do_livro_recusado(self):
        conteudo = {"motivo": "x", "campos": {"data_revisao": "2027-01-15"}}
        codigo, _saida, _erro = self.rodar(ledger, "corrigir", FICHA_ID, self.arquivo_entrada("c.json", conteudo))
        self.assertEqual(codigo, 2)


class TesteRevisar(CasoLivro):
    def snapshot_novo(self, liquidez=None, preco=None, volume_sem_dado=True, asset_key=None, as_of="2027-03-01T12:00:00Z"):
        def ajustar(snapshot):
            snapshot["as_of"] = as_of
            if asset_key:
                snapshot["asset_key"] = asset_key
            if liquidez is not None:
                snapshot["mercado"]["liquidez_soma_usd"]["valor"] = liquidez
            if preco is not None:
                snapshot["mercado"]["preco_usd"]["valor"] = preco
            if volume_sem_dado:
                snapshot["mercado"]["volume_24h_usd"] = {"valor": None, "estado": "sem_dado", "motivo": "par sem volume", "source_url": None, "observed_at": None}

        self.gravar_snapshot(NOVO_SNAPSHOT, ajustar)

    def preparar(self):
        self.fluxo_completo()
        self.registrar()

    def test_checar_avalia_cada_invalidacao(self):
        self.preparar()
        self.snapshot_novo(liquidez=40000.0, preco=0.01)
        codigo, saida, erro = self.rodar(revisar, "checar", FICHA_ID, NOVO_SNAPSHOT, "--json")
        self.assertEqual(codigo, 0, erro)
        resultado = json.loads(saida)
        estados = {item["metrica"]: item["estado"] for item in resultado["resultados"]}
        self.assertEqual(estados["liquidez_soma_usd"], "disparada")
        self.assertEqual(estados["preco_usd"], "não disparada")
        self.assertEqual(estados["volume_24h_usd"], "sem dado")
        volume = next(item for item in resultado["resultados"] if item["metrica"] == "volume_24h_usd")
        self.assertIsNone(volume["valor_atual"]["valor"])
        self.assertIsNone(volume["condicao_verdadeira"])
        codigo, saida, _erro = self.rodar(revisar, "checar", FICHA_ID, NOVO_SNAPSHOT)
        self.assertEqual(codigo, 0)
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])

    def test_checar_depois_do_prazo_marca_prazo_vencido(self):
        self.preparar()
        self.gravar_snapshot(NOVO_SNAPSHOT, lambda snapshot: snapshot.__setitem__("as_of", "2027-07-01T12:00:00Z"))
        codigo, saida, _erro = self.rodar(revisar, "checar", FICHA_ID, NOVO_SNAPSHOT, "--json")
        self.assertEqual(codigo, 0)
        estados = {item["estado"] for item in json.loads(saida)["resultados"]}
        self.assertEqual(estados, {"prazo vencido"})

    def test_checar_outro_ativo_da_codigo_2(self):
        self.preparar()
        self.snapshot_novo(asset_key="arbitrum:0x00000000000000000000000000000000000000aa")
        codigo, _saida, _erro = self.rodar(revisar, "checar", FICHA_ID, NOVO_SNAPSHOT)
        self.assertEqual(codigo, 2)

    def test_registrar_revisao_tira_da_lista_de_pendentes(self):
        self.preparar()
        codigo, saida, _erro = self.rodar(revisar, "pendentes", "--data", "2027-03-08")
        self.assertIn(FICHA_ID, saida)
        self.snapshot_novo(liquidez=40000.0, preco=0.01, as_of="2027-03-08T09:00:00Z")
        self.definir_agora("2027-03-08T10:00:00Z")
        codigo, saida, erro = self.rodar(
            revisar,
            "registrar",
            FICHA_ID,
            "--desfecho",
            "liquidez caiu abaixo do limiar",
            "--decisao-tomada",
            "encerrei o acompanhamento",
            "--retorno-vs-btc",
            "-0.4",
            "--snapshot-novo",
            NOVO_SNAPSHOT,
        )
        self.assertEqual(codigo, 0, erro)
        revisao = self.registros()[-1]
        self.assertEqual(revisao["tipo"], "revisao")
        self.assertEqual(revisao["ref"], self.registros()[0]["hash"])
        self.assertEqual(revisao["retorno_vs_btc"]["valor"], -0.4)
        self.assertTrue(revisao["retorno_vs_btc"]["source_url"])
        self.assertEqual(len(revisao["checagem"]["resultados"]), 3)
        codigo, saida, _erro = self.rodar(revisar, "pendentes", "--data", "2027-03-08")
        self.assertNotIn(FICHA_ID, saida)
        codigo, saida, erro = self.rodar(ledger, "verify")
        self.assertEqual(codigo, 0, saida + erro)

    def test_retorno_ausente_vira_sem_dado(self):
        self.preparar()
        self.snapshot_novo(as_of="2027-03-08T09:00:00Z")
        self.definir_agora("2027-03-08T10:00:00Z")
        codigo, _saida, erro = self.rodar(
            revisar, "registrar", FICHA_ID, "--desfecho", "sem novidade", "--decisao-tomada", "mantive", "--snapshot-novo", NOVO_SNAPSHOT
        )
        self.assertEqual(codigo, 0, erro)
        retorno = self.registros()[-1]["retorno_vs_btc"]
        self.assertTrue(comum.eh_sem_dado(retorno))
        self.assertIsNone(retorno["valor"])

    def test_revisar_ficha_fora_do_livro_da_codigo_2(self):
        codigo, _saida, _erro = self.rodar(revisar, "registrar", FICHA_ID, "--desfecho", "x", "--decisao-tomada", "y")
        self.assertEqual(codigo, 2)


class TesteValidacaoDoLivro(CasoLivro):
    def test_registrar_exige_validacao_ok(self):
        self.fluxo_completo()
        self.assertTrue(validar_ficha.validar(FICHA_ID)[0])
        (self.dados / "fichas" / FICHA_ID / "ficha.md").unlink()
        codigo, _saida, erro = self.registrar()
        self.assertEqual(codigo, 1)
        self.assertIn("ficha.md", erro)


if __name__ == "__main__":
    unittest.main()
