from __future__ import annotations

import contextlib
import io
import json
import os
import threading
from typing import Any, Dict, List

from apoio import resposta_fixture

import cadeia
import comum
import desfechos
import descobrir
import ficha
import ledger
import linguagem
import snapshot
import verificar_funil
from test_correcao_desfechos import ClienteDeRoteiro
from test_decisoes_descoberta import BaseDescobertaDecisoes, BaseDesfechosDecisoes, copia_do_protocolo, par_c
from test_descobrir import CenarioFalso, tokens_padrao
from test_desfechos import CHAVE_C, ENDERECO_C, RUN_ID, SHA_PROTOCOLO_ATUAL, url_dex
from test_fichas import FICHA_ID
from test_ledger import CasoLivro

URL_C = url_dex("ethereum", ENDERECO_C)


def documentos_json(texto: str) -> List[Any]:
    decodificador = json.JSONDecoder()
    documentos = []
    posicao = 0
    while True:
        while posicao < len(texto) and texto[posicao].isspace():
            posicao += 1
        if posicao >= len(texto):
            return documentos
        documento, posicao = decodificador.raw_decode(texto, posicao)
        documentos.append(documento)


class TesteFlagsValemSoNaAbertura(BaseDescobertaDecisoes):
    def test_medir_ou_forcar_numa_run_aberta_sem_essas_flags_sai_com_dois(self):
        cenario = CenarioFalso(tokens_padrao())
        self.assertEqual(self.rodar(cenario, "coletar")[0], 0)
        run_id = self.ultima_run()
        registros_antes = len(self.execucoes())
        for acao, flag in (("tudo", "--medir"), ("tudo", "--forcar"), ("preparar", "--medir")):
            with self.subTest(acao=acao, flag=flag):
                codigo, saida = self.rodar(cenario, acao, flag)
                self.assertEqual(codigo, 2, saida)
                self.assertIn(flag, saida)
                self.assertIn("valem só na abertura", saida)
                self.assertEqual(cenario.chamadas["executar_gate"], 0)
                self.assertEqual(len(self.execucoes()), registros_antes)
                estado = descobrir.ler_estado(run_id)
                self.assertEqual(estado["status"], "aberta")
                self.assertFalse(estado["flags"]["medir"])
                self.assertEqual(self.estado_dos_estagios(run_id)["universo"], "pendente")

    def test_run_aberta_com_medir_continua_sem_repetir_a_flag(self):
        cenario = CenarioFalso(tokens_padrao())
        self.assertEqual(self.rodar(cenario, "coletar", "--medir")[0], 0)
        run_id = self.ultima_run()
        codigo, saida = self.rodar(cenario, "tudo")
        self.assertEqual(codigo, 0, saida)
        self.assertTrue(self.fins(run_id)[0]["flags"]["medir"])


class TesteProtocoloEditadoComRunAberta(BaseDescobertaDecisoes):
    def test_mesmo_dia_diz_como_continuar_e_outro_dia_aplica_o_m8_antes(self):
        cenario = CenarioFalso(tokens_padrao())
        self.assertEqual(self.rodar(cenario, "coletar")[0], 0)
        antiga = self.ultima_run()
        editado = self.protocolo_modificado(provisorios=[])
        codigo, saida = self.rodar(cenario, "gate", "--run-id", antiga, caminho_protocolo=editado)
        self.assertEqual(codigo, 1, saida)
        self.assertIn("restaure-o", saida)
        self.assertIn("em outro dia UTC (M8)", saida)
        self.assertEqual(descobrir.ler_estado(antiga)["status"], "aberta")
        self.definir_agora("2026-12-08T12:00:00Z")
        codigo, saida = self.rodar(cenario, "tudo", caminho_protocolo=editado)
        self.assertEqual(codigo, 1, saida)
        self.assertIn("mesmo dia UTC", saida)
        self.assertEqual(self.fins(antiga)[0]["status"], "falhou")
        self.assertEqual(descobrir.ler_estado(antiga)["status"], "falhou")
        codigo, saida = self.rodar(cenario, "tudo", caminho_protocolo=editado)
        self.assertEqual(codigo, 0, saida)
        self.assertNotEqual(self.ultima_run(), antiga)


class TesteOrientacaoDoM8(BaseDescobertaDecisoes):
    def abrir_antes_da_meia_noite(self, cenario: CenarioFalso) -> str:
        self.definir_agora("2026-12-07T23:50:00Z")
        self.assertEqual(self.rodar(cenario, "coletar")[0], 0)
        run_id = self.ultima_run()
        self.definir_agora("2026-12-08T00:05:00Z")
        return run_id

    def test_estado_em_outro_dia_nao_indica_estagio_que_o_m8_recusa(self):
        cenario = CenarioFalso(tokens_padrao())
        run_id = self.abrir_antes_da_meia_noite(cenario)
        codigo, saida = self.rodar(cenario, "estado")
        self.assertEqual(codigo, 0, saida)
        self.assertNotIn("próximo: descobrir.py universo", saida)
        self.assertIn("próximo: descobrir.py coletar", saida)
        self.assertIn("M8", saida)
        self.assertEqual(descobrir.ler_estado(run_id)["status"], "aberta")
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])

    def test_coletar_em_outro_dia_marca_a_run_antiga_como_falhou_e_abre_outra(self):
        cenario = CenarioFalso(tokens_padrao())
        antiga = self.abrir_antes_da_meia_noite(cenario)
        codigo, saida = self.rodar(cenario, "coletar")
        self.assertEqual(codigo, 0, saida)
        self.assertNotEqual(self.ultima_run(), antiga)
        self.assertEqual(self.fins(antiga)[0]["status"], "falhou")
        self.assertIn("mesmo dia UTC", self.fins(antiga)[0]["erros"][0])
        self.assertTrue(self.inicios()[-1]["as_of_utc"].startswith("2026-12-08"))

    def test_estagio_concluido_reimpresso_em_outro_dia_nao_indica_o_seguinte(self):
        cenario = CenarioFalso(tokens_padrao())
        run_id = self.abrir_antes_da_meia_noite(cenario)
        codigo, saida = self.rodar(cenario, "coletar", "--run-id", run_id)
        self.assertEqual(codigo, 0, saida)
        self.assertIn("já concluído", saida)
        self.assertNotIn("próximo: descobrir.py universo", saida)
        self.assertIn("próximo: descobrir.py coletar", saida)
        self.assertEqual(descobrir.ler_estado(run_id)["status"], "aberta")

    def test_run_que_falhou_mostra_o_motivo_e_o_caminho(self):
        cenario = CenarioFalso(tokens_padrao())
        run_id = self.abrir_antes_da_meia_noite(cenario)
        self.assertEqual(self.rodar(cenario, "universo", "--run-id", run_id)[0], 1)
        codigo, saida = self.rodar(cenario, "universo", "--run-id", run_id)
        self.assertEqual(codigo, 1, saida)
        self.assertIn("mesmo dia UTC", saida)
        self.assertIn("descobrir.py coletar abre outra run", saida)
        codigo, saida = self.rodar(cenario, "estado", "--run-id", run_id)
        self.assertEqual(codigo, 0, saida)
        self.assertIn("motivo da falha:", saida)
        self.assertIn("mesmo dia UTC", saida)
        self.assertIn("próximo: descobrir.py coletar", saida)


class TesteSaidaJsonDaDescoberta(BaseDescobertaDecisoes):
    def rodar_com_erro(self, cenario: CenarioFalso, *argv: str):
        erro = io.StringIO()
        with contextlib.redirect_stderr(erro):
            codigo, saida = self.rodar(cenario, *argv)
        return codigo, saida, erro.getvalue()

    def test_preparar_json_so_imprime_documentos_json(self):
        cenario = CenarioFalso(tokens_padrao())
        codigo, saida, _erro = self.rodar_com_erro(cenario, "preparar", "--json")
        self.assertEqual(codigo, 0, saida)
        documentos = documentos_json(saida)
        self.assertEqual(documentos[-1]["run_id"], self.ultima_run())
        self.assertEqual(documentos[-1]["proximo"], f"descobrir.py gate --run-id {self.ultima_run()}")
        self.assertEqual(documentos[-1]["dia_utc"], "2026-12-07")

    def test_preparar_json_manda_avisos_para_a_saida_de_erro(self):
        cenario = CenarioFalso(tokens_padrao())
        self.assertEqual(self.rodar(cenario, "coletar")[0], 0)
        antiga = self.ultima_run()
        self.definir_agora("2026-12-08T10:00:00Z")
        codigo, saida, erro = self.rodar_com_erro(cenario, "preparar", "--json")
        self.assertEqual(codigo, 0, saida)
        documentos = documentos_json(saida)
        self.assertNotEqual(documentos[-1]["run_id"], antiga)
        self.assertIn("mesmo dia UTC", erro)
        codigo, saida, _erro = self.rodar_com_erro(cenario, "preparar", "--json")
        self.assertEqual(codigo, 0, saida)
        self.assertTrue(any(documento.get("ja_concluido") for documento in documentos_json(saida)))

    def test_estado_json_sem_run_imprime_null(self):
        codigo, saida = self.rodar(CenarioFalso(tokens_padrao()), "estado", "--json")
        self.assertEqual(codigo, 0, saida)
        self.assertIsNone(json.loads(saida))


class TesteCongeladoPeloArquivoComProvisorios(BaseDescobertaDecisoes):
    def test_protocolo_congelado_no_arquivo_com_provisorios_sai_com_quatro(self):
        caminho = self.protocolo_modificado(estado="congelado", congelado_em="2026-12-07T10:00:00Z", provisorios=["gate.liq_inflada_fracao_material"])
        cenario = CenarioFalso(tokens_padrao())
        for acao in ("tudo", "preparar"):
            with self.subTest(acao=acao):
                codigo, saida = self.rodar(cenario, acao, caminho_protocolo=caminho)
                self.assertEqual(codigo, 4, saida)
                self.assertIn("gate.liq_inflada_fracao_material", saida)
                self.assertEqual(self.inicios(), [])
                self.assertEqual(cenario.chamadas["baixar_markets"], 0)

    def test_referencia_congelada_ignora_protocolo_com_provisorios(self):
        protocolo = {"estado": "congelado", "congelado_em": "2026-12-07T10:00:00Z", "provisorios": ["gate.liq_inflada_fracao_material"]}
        registros = [{"tipo": "inicio", "protocolo_versao": "v1", "protocolo_congelado": True, "protocolo_sha256": "ab" * 32, "flags": {}}]
        self.assertIsNone(descobrir.referencia_congelada(registros, "v1", protocolo))
        protocolo["provisorios"] = []
        self.assertEqual(descobrir.referencia_congelada(registros, "v1", protocolo), "ab" * 32)


class TesteSecoesForaDoFormato(BaseDescobertaDecisoes):
    def test_secao_que_nao_e_objeto_sai_com_dois_sem_abrir_run(self):
        casos = [("reconfirmacao", "nv_salvo_sem_negociacao_1h"), ("gate", 5)]
        casos += [(secao, 5) for secao in descobrir.SECOES_OBJETO_DO_PROTOCOLO]
        casos += [("estagios", ["mesmo_dia_utc"]), ("cooldown", "7")]
        for secao, conteudo in casos:
            with self.subTest(secao=secao):
                caminho = self.protocolo_modificado(**{secao: conteudo})
                codigo, saida = self.rodar(CenarioFalso(tokens_padrao()), "coletar", caminho_protocolo=caminho)
                self.assertEqual(codigo, 2, saida)
                self.assertIn(secao, saida)
                self.assertEqual(self.inicios(), [])

    def test_arquivo_do_protocolo_que_nao_e_objeto_sai_com_dois(self):
        caminho = self.protocolo_modificado()
        caminho.write_text(json.dumps([{"versao": "protocolo_descoberta_v1"}]), encoding="utf-8")
        codigo, saida = self.rodar(CenarioFalso(tokens_padrao()), "coletar", caminho_protocolo=caminho)
        self.assertEqual(codigo, 2, saida)
        self.assertIn("não é um objeto JSON", saida)
        self.assertEqual(self.inicios(), [])

    def test_snapshot_com_gate_que_nao_e_objeto_vira_erro_de_entrada(self):
        protocolo = copia_do_protocolo()
        protocolo["gate"] = 5
        with self.assertRaises(snapshot.ErroColeta) as contexto:
            snapshot.coletar(object(), "ethereum:0x" + "11" * 20, protocolo=protocolo)
        self.assertEqual(contexto.exception.codigo, snapshot.CODIGO_ENTRADA_INVALIDA)

    def test_investidor_json_com_custos_fora_do_formato_usa_o_custo_fixo(self):
        pasta = self.dados / "config"
        pasta.mkdir(parents=True, exist_ok=True)
        for conteudo in ({"custos": "2%"}, ["lista"]):
            with self.subTest(conteudo=conteudo):
                (pasta / "investidor.json").write_text(json.dumps(conteudo), encoding="utf-8")
                self.assertEqual(desfechos._custos(copia_do_protocolo())["origem"], "protocolo.custo_fixo_pct")
        codigo, saida = self.rodar(CenarioFalso(tokens_padrao()), "coletar")
        self.assertEqual(codigo, 0, saida)


class ClienteQueCruzaAMeiaNoite(ClienteDeRoteiro):
    def __init__(self, roteiro: Dict[str, Any], instante_da_chamada: str):
        super().__init__(roteiro)
        self.instante_da_chamada = instante_da_chamada

    def _executar_rede(self, metodo, url, corpo, timeout):
        os.environ["CRIPTON_AGORA"] = self.instante_da_chamada
        return super()._executar_rede(metodo, url, corpo, timeout)


class TesteLeituraDeMorteDatadaPelaObservacao(BaseDesfechosDecisoes):
    def primeira_leitura_depois_da_meia_noite(self) -> None:
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])
        self.definir_agora("2026-11-30T23:58:00Z")
        primeira = desfechos.coletar(ClienteQueCruzaAMeiaNoite({URL_C: [(200, [])]}, "2026-12-01T00:03:00Z"), "2026-11-30")
        self.assertEqual(primeira["provisorias"], 1, primeira)

    def test_dia_da_leitura_e_o_dia_do_observed_at(self):
        self.primeira_leitura_depois_da_meia_noite()
        leitura = self.provisorias()[0]
        self.assertEqual(leitura["observed_at"], "2026-12-01T00:03:00Z")
        self.assertEqual(leitura["dia_utc"], "2026-12-01")

    def test_resposta_do_cache_no_mesmo_dia_nao_confirma_a_morte(self):
        self.primeira_leitura_depois_da_meia_noite()
        self.definir_agora("2026-12-01T11:00:00Z")
        cliente = ClienteDeRoteiro({URL_C: [(200, [par_c(50000.0, 25.0, digitos="98")])]})
        segunda = desfechos.coletar(cliente, comum.hoje_utc())
        self.assertEqual(cliente.pedidos, [])
        self.assertEqual((segunda["morto"], segunda["provisorias"]), (0, 1), segunda)
        self.assertEqual(self.linhas_desfechos(), [])
        self.assertEqual(len(self.provisorias()), 1)
        self.definir_agora("2026-12-02T11:00:00Z")
        terceira = desfechos.coletar(ClienteDeRoteiro({URL_C: [(200, [])]}), comum.hoje_utc())
        self.assertEqual(terceira["morto"], 1, terceira)
        linha = self.por_chave(CHAVE_C)
        self.assertEqual([leitura["observed_at"][:10] for leitura in linha["leituras_morte"]], ["2026-12-01", "2026-12-02"])
        self.assertEqual(verificar_funil.verificar_linha_morta("x", linha, {"parametros_desfechos": self.copia()}), [])

    def test_verificar_funil_acusa_morte_com_duas_leituras_do_mesmo_dia(self):
        leitura = {"dia_utc": "2026-11-30", "observed_at": "2026-12-01T00:03:00Z"}
        linha = {"tipo": "desfecho", "seq": 1, "run_id": RUN_ID, "asset_key": CHAVE_C, "horizonte_meses": 3, "estado": "morto", "protocolo_sha256": SHA_PROTOCOLO_ATUAL, "leituras_morte": [leitura, dict(leitura, dia_utc="2026-12-01")]}
        inicio = {"tipo": "inicio", "run_id": RUN_ID, "protocolo_sha256": SHA_PROTOCOLO_ATUAL, "parametros_desfechos": self.copia()}
        erros = verificar_funil.verificar_desfechos([inicio], [linha], None)
        self.assertTrue(any("mesmo dia UTC de observed_at" in erro for erro in erros), erros)
        self.assertTrue(any("exige 2" in erro for erro in erros), erros)


class ClienteQueEspera:
    def __init__(self, real: Any, liberar: threading.Event, chegou: threading.Event):
        self.real = real
        self.liberar = liberar
        self.chegou = chegou

    def get_json(self, url: str, **opcoes: Any) -> Any:
        self.chegou.set()
        self.liberar.wait(10)
        return self.real.get_json(url, **opcoes)


class TesteColetasSimultaneasDeDesfechos(BaseDesfechosDecisoes):
    def test_segunda_coleta_espera_a_primeira_e_nao_duplica_a_chave(self):
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])
        self.definir_agora("2026-11-30T12:00:00Z")
        self.assertEqual(self.coletar_c([])["provisorias"], 1)
        self.definir_agora("2026-12-01T12:00:00Z")
        respostas = [resposta_fixture(URL_C, [])]
        liberar, chegou = threading.Event(), threading.Event()
        resultados: Dict[str, Any] = {}

        def coletar(nome: str, cliente: Any) -> None:
            try:
                resultados[nome] = desfechos.coletar(cliente, comum.hoje_utc())
            except Exception as erro:
                resultados[nome] = erro

        fio_a = threading.Thread(target=coletar, args=("a", ClienteQueEspera(self.cliente(respostas), liberar, chegou)))
        fio_a.start()
        self.assertTrue(chegou.wait(10))
        fio_b = threading.Thread(target=coletar, args=("b", self.cliente(respostas)))
        with contextlib.redirect_stderr(io.StringIO()):
            fio_b.start()
            fio_b.join(0.5)
            segunda_bloqueada = fio_b.is_alive()
            liberar.set()
            fio_a.join(10)
            fio_b.join(10)
        self.assertTrue(segunda_bloqueada)
        self.assertEqual(resultados["a"]["morto"], 1, resultados)
        self.assertEqual(resultados["b"]["morto"], 0, resultados)
        chaves = [(linha["run_id"], linha["asset_key"], linha["horizonte_meses"]) for linha in self.linhas_desfechos()]
        self.assertEqual(len(chaves), 1, chaves)

    def test_verificar_funil_e_resumo_tratam_chave_repetida(self):
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])
        self.definir_agora("2026-12-01T12:00:00Z")
        linha = {"tipo": "desfecho", "run_id": RUN_ID, "asset_key": CHAVE_C, "horizonte_meses": 3, "estado": "sem_dado", "protocolo_sha256": SHA_PROTOCOLO_ATUAL, "evento": None}
        cadeia.acrescentar(desfechos.caminho_desfechos(), linha)
        cadeia.acrescentar(desfechos.caminho_desfechos(), linha)
        erros = verificar_funil.verificar_desfechos(cadeia.ler(desfechos.caminho_execucoes()), self.linhas_desfechos(), None)
        self.assertTrue(any("repetida" in erro for erro in erros), erros)
        resumo = desfechos.resumir("2026-12-01")
        self.assertEqual(resumo["por_coorte"][RUN_ID]["3"]["linhas"], 1)
        self.assertEqual(resumo["linhas_repetidas"], 1)
        self.assertIn("linhas repetidas", desfechos.texto_do_resumo(resumo))


class TesteToleranciaQueImpedeAMorte(BaseDesfechosDecisoes):
    def test_tolerancia_fora_do_suportado_e_erro_de_configuracao(self):
        for tolerancia in (0, -1, 2.5, "2", True):
            with self.subTest(tolerancia=tolerancia):
                protocolo = copia_do_protocolo()
                protocolo["desfechos"]["tolerancia_dias"] = tolerancia
                with self.assertRaises(ValueError):
                    desfechos.conferir_parametros_de_desfechos(protocolo)

    def test_tolerancia_zero_com_uma_leitura_e_aceita(self):
        protocolo = copia_do_protocolo()
        protocolo["desfechos"]["tolerancia_dias"] = 0
        protocolo["desfechos"]["morte_leituras_min"] = 1
        desfechos.conferir_parametros_de_desfechos(protocolo)

    def test_copia_com_tolerancia_que_impede_a_morte_sai_com_dois(self):
        self.definir_agora("2026-11-30T12:00:00Z")
        self.gravar_run_com_copia(self.copia(tolerancia_dias=0), [self.membro(CHAVE_C, None, 0.0005)])
        saida, erro = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro):
            codigo = desfechos.main(["coletar", "--offline", "--fixtures", str(self.criar_fixtures([resposta_fixture(URL_C, [])]))])
        self.assertEqual(codigo, 2, erro.getvalue())
        self.assertIn("tolerancia_dias", erro.getvalue())
        self.assertEqual(self.provisorias(), [])


class TesteResumoDasMortesProvisorias(BaseDesfechosDecisoes):
    def test_janela_fechada_nao_aparece_como_aguardando(self):
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])
        self.definir_agora("2026-11-30T12:00:00Z")
        self.coletar_c([])
        aberta = desfechos.resumir("2026-12-02")
        self.assertEqual((aberta["mortes_provisorias"], aberta["mortes_provisorias_janela_fechada"]), (1, 0))
        fechada = desfechos.resumir("2026-12-10")
        self.assertEqual((fechada["mortes_provisorias"], fechada["mortes_provisorias_janela_fechada"]), (0, 1))
        texto = desfechos.texto_do_resumo(fechada)
        self.assertNotIn("aguardando leitura em outro dia UTC", texto)
        self.assertIn("janela de tolerância já fechada", texto)
        self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])


class TesteMotivoDeTokenVivoSemLiquidezConservadora(BaseDesfechosDecisoes):
    def test_par_v2_inflado_com_reportada_alta_nao_fala_em_morte(self):
        self.definir_agora("2026-11-30T12:00:00Z")
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])
        self.coletar_c([par_c(5000000.0, 0.2, rotulo="v2")])
        linha = self.por_chave(CHAVE_C)
        self.assertEqual(linha["estado"], "sem_dado")
        self.assertIn("sem dado confiavel", linha["motivo"])
        self.assertNotIn("morte", linha["motivo"])

    def test_par_v2_inflado_com_reportada_baixa_continua_morte_nao_confirmada(self):
        self.definir_agora("2026-11-30T12:00:00Z")
        self.gravar_run(membros=[self.membro(CHAVE_C, None, 0.0005)])
        self.coletar_c([par_c(500.0, 0.00002, rotulo="v2")])
        self.assertIn("morte não confirmada", self.por_chave(CHAVE_C)["motivo"])


class TesteVerFichaRegistrada(CasoLivro):
    def test_ver_indica_revisao_e_data_efetiva_com_correcao(self):
        self.fluxo_completo()
        self.assertEqual(self.registrar()[0], 0)
        original = ledger.registros()[0]["data_revisao"]
        codigo, saida, erro = self.rodar(ficha, "ver", FICHA_ID)
        self.assertEqual(codigo, 0, erro)
        proximo = [linha for linha in saida.splitlines() if linha.startswith("Próximo passo:")][0]
        self.assertNotIn("ledger.py registrar", proximo)
        self.assertIn("revisar.py pendentes", proximo)
        self.assertIn(f"revisão em {original}", saida)
        conteudo = {"motivo": "Revisão antecipada por desbloqueio de tokens.", "campos": {"data_revisao": "2027-01-15"}}
        codigo, _saida, erro = self.rodar(ledger, "corrigir", FICHA_ID, self.arquivo_entrada("correcao.json", conteudo))
        self.assertEqual(codigo, 0, erro)
        codigo, saida, erro = self.rodar(ficha, "ver", FICHA_ID)
        self.assertEqual(codigo, 0, erro)
        self.assertIn("revisão em 2027-01-15", saida)
        self.assertNotIn(f"revisão em {original}", saida)
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
