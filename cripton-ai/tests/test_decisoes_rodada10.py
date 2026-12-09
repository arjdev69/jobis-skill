from __future__ import annotations

import json
import unittest
import urllib.request
from typing import Any, Dict, List, Optional

import apoio
from test_decisoes_ficha_f6 import CasoFichaComFalhaNoGate, falha_de_status, url_dex_pares
from test_decisoes_g3j import DETALHE_FIXO, LOCATION_MALFORMADO, cliente_com_cabecalhos
from test_decisoes_gate_f import SemRedeReal, resposta_http
from test_documentacao_g3h_fechamento import linha_que_comeca_com
from test_gate import AGORA_PADRAO, PROTOCOLO, SIMBOLOS_TOP, CasoGate, Cenario
from test_integracao import executar

import comum
import ficha
import gate
import http_util
import linguagem
import quarentena
import validar_ficha

URL_COINGECKO_SINTETICA = "https://api.coingecko.com/api/v3/coins/ethereum/contract/sintetico"
HEX64 = "ab" * 32
INICIO_G3J_NA_REFERENCIA = "- Redirecionamento com Location que o `urllib` não consegue interpretar (G3j)"
INICIO_G3J_NA_SKILL = "- **G3j**"
INICIO_ITEM_N = "- (n) "
INICIO_VALORES_RASTREAVEIS = "Números que não são dado observado ficam fora dessa regra"
INICIO_FICHA_E_LIVRO_NA_SKILL = "Ficha e livro:"
INICIO_FECHAR_NA_SKILL = "9. **Fechar.**"


def snapshot_com_coingecko(cenario: Cenario, decimais: Optional[int], fonte: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    simbolo = cenario.simbolo.lower()
    coingecko = {
        "fonte": "coingecko",
        "source_url": URL_COINGECKO_SINTETICA,
        "observed_at": AGORA_PADRAO,
        "symbol": quarentena.texto_emissor(simbolo),
        "symbol_chave": quarentena.chave_de_comparacao(simbolo),
        "decimals": decimais,
        "gecko_id": cenario.gecko_id,
        "endereco_plataforma": cenario.endereco,
    }
    coingecko.update(fonte or {})
    membro = cenario.membro()
    return {
        "asset_key": f"{cenario.rede}:{cenario.endereco}",
        "identidade": {"fontes": [coingecko]},
        "mercado": {"pares": membro["pares"], "fonte_pares": membro["fontes"]["dexscreener"]},
    }


class CasoGateDaRodada10(CasoGate):
    def rodar_investigar(self, cenario: Cenario, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        contexto = gate.contexto_de_snapshot(snapshot, PROTOCOLO, simbolos_top=SIMBOLOS_TOP)
        return gate.executar_gate(self.cliente_de(cenario.respostas()), contexto, {"goplus": 1})


class TesteF7IsOpenSourceComAFonteDoGoPlus(CasoGateDaRodada10):
    def test_g5_aprovado_pelo_goplus_grava_o_campo_com_a_fonte_do_goplus(self):
        cenario = Cenario()
        cenario.status_sourcify = 404
        cenario.sourcify = {"error": "not found"}
        resultado = self.rodar(cenario)
        g3 = resultado["etapas"]["G3"]
        g5 = resultado["etapas"]["G5"]
        self.assertEqual(g5["estado"], gate.ESTADO_OK)
        self.assertEqual(g5["brutos"]["prova_codigo"], "goplus is_open_source")
        self.assertEqual(g5["brutos"]["is_open_source_goplus"], comum.valor(1, gate.url_goplus(cenario.rede, cenario.endereco), g3["observed_at"]))
        self.assertIsNotNone(g3["observed_at"])
        self.assertNotEqual(g5["brutos"]["is_open_source_goplus"]["observed_at"], None)

    def test_goplus_sem_o_campo_deixa_o_valor_nulo(self):
        cenario = Cenario()
        cenario.status_sourcify = 404
        cenario.sourcify = {"error": "not found"}
        cenario.goplus = {chave: valor for chave, valor in cenario.goplus.items() if chave != "is_open_source"}
        g5 = self.rodar(cenario)["etapas"]["G5"]
        self.assertIsNone(g5["brutos"]["is_open_source_goplus"])
        self.assertEqual(g5["nao_verificado"], [gate.NV_SOURCIFY])

    def test_goplus_com_codigo_fechado_e_sourcify_respondido_veta_com_o_valor_rastreavel(self):
        cenario = Cenario()
        cenario.status_sourcify = 404
        cenario.sourcify = {"error": "not found"}
        cenario.goplus = dict(cenario.goplus, is_open_source="0")
        resultado = self.rodar(cenario)
        g5 = resultado["etapas"]["G5"]
        self.assertEqual(g5["estado"], gate.ESTADO_VETO)
        self.assertEqual(g5["brutos"]["is_open_source_goplus"]["valor"], 0)
        self.assertEqual(g5["brutos"]["is_open_source_goplus"]["source_url"], gate.url_goplus(cenario.rede, cenario.endereco))


class TesteF8DecimaisComAFonteDoCoinGecko(CasoGateDaRodada10):
    def test_contexto_grava_os_decimais_como_valor_rastreavel(self):
        contexto = gate.contexto_de_snapshot(snapshot_com_coingecko(Cenario(), 18), PROTOCOLO)
        self.assertEqual(contexto["decimais_coingecko"], comum.valor(18, URL_COINGECKO_SINTETICA, AGORA_PADRAO))

    def test_sem_decimais_no_coingecko_o_contexto_fica_nulo(self):
        self.assertIsNone(gate.contexto_de_snapshot(snapshot_com_coingecko(Cenario(), None), PROTOCOLO)["decimais_coingecko"])

    def test_decimais_divergentes_continuam_vetando_no_g0(self):
        cenario = Cenario()
        resultado = self.rodar_investigar(cenario, snapshot_com_coingecko(cenario, 6))
        g0 = resultado["etapas"]["G0"]
        self.assertIn(gate.G_ID_DIVERGENTE, g0["vetos"])
        self.assertEqual(g0["brutos"]["decimais_coingecko"], comum.valor(6, URL_COINGECKO_SINTETICA, AGORA_PADRAO))

    def test_decimais_iguais_nao_vetam(self):
        cenario = Cenario()
        g0 = self.rodar_investigar(cenario, snapshot_com_coingecko(cenario, 18))["etapas"]["G0"]
        self.assertNotIn(gate.G_ID_DIVERGENTE, g0["vetos"])
        self.assertEqual(g0["brutos"]["decimals"], 18)

    def test_no_descobrir_os_decimais_continuam_nulos(self):
        self.assertIsNone(self.rodar(Cenario())["etapas"]["G0"]["brutos"]["decimais_coingecko"])


class TesteF9NParesSemRespostaNaoAfirmaZero(CasoGateDaRodada10):
    def test_consulta_sem_resposta_grava_n_pares_sem_dado(self):
        cenario = Cenario()
        snapshot = snapshot_com_coingecko(cenario, 18)
        snapshot["mercado"] = {"pares": [], "fonte_pares": {"source_url": url_dex_pares(cenario), "observed_at": None, "falha": "HTTP 503"}}
        g1 = self.rodar_investigar(cenario, snapshot)["etapas"]["G1"]
        self.assertEqual(g1["nao_verificado"], [gate.NV_LIQUIDEZ])
        self.assertEqual(g1["brutos"]["n_pares"], comum.sem_dado(gate.MOTIVO_PARES_SEM_RESPOSTA, url_dex_pares(cenario)))
        self.assertEqual(g1["brutos"]["motivo"], gate.MOTIVO_PARES_SEM_RESPOSTA)
        self.assertEqual(validar_ficha.checar_numeros({"gate": {"etapas": {"G1": g1}}}), [])

    def test_consulta_respondida_sem_pares_continua_zero_observado(self):
        cenario = Cenario()
        snapshot = snapshot_com_coingecko(cenario, 18)
        snapshot["mercado"] = {"pares": [], "fonte_pares": {"source_url": url_dex_pares(cenario), "observed_at": AGORA_PADRAO, "falha": None}}
        g1 = self.rodar_investigar(cenario, snapshot)["etapas"]["G1"]
        self.assertEqual(g1["brutos"]["n_pares"], 0)
        self.assertEqual(g1["brutos"]["motivo"], "sem pares do token nas redes do v0")
        self.assertEqual(g1["nao_verificado"], [gate.NV_LIQUIDEZ])
        self.assertEqual(validar_ficha.checar_numeros({"gate": {"etapas": {"G1": g1}}}), [])

    def test_resposta_fora_do_formato_grava_n_pares_sem_dado_com_a_data_da_resposta(self):
        cenario = Cenario()
        snapshot = snapshot_com_coingecko(cenario, 18)
        snapshot["mercado"] = {"pares": [], "fonte_pares": {"source_url": url_dex_pares(cenario), "observed_at": AGORA_PADRAO, "falha": "resposta do DEX Screener fora do formato"}}
        g1 = self.rodar_investigar(cenario, snapshot)["etapas"]["G1"]
        self.assertEqual(g1["nao_verificado"], [gate.NV_LIQUIDEZ])
        self.assertEqual(g1["brutos"]["n_pares"], comum.sem_dado(gate.MOTIVO_PARES_FORA_DO_FORMATO, url_dex_pares(cenario), AGORA_PADRAO))
        self.assertEqual(g1["brutos"]["motivo"], gate.MOTIVO_PARES_FORA_DO_FORMATO)

    def test_no_descobrir_a_fonte_dos_pares_nao_traz_falha(self):
        self.assertNotIn("falha", Cenario().contexto()["fontes_mercado"])
        self.assertIsNone(gate.contexto_de_snapshot(snapshot_com_coingecko(Cenario(), 18), PROTOCOLO)["fontes_mercado"]["falha"])

    def test_motivos_sem_vocabulario_proibido(self):
        self.assertEqual(gate.MOTIVO_PARES_SEM_RESPOSTA, "consulta de pares sem resposta")
        for motivo in (gate.MOTIVO_PARES_SEM_RESPOSTA, gate.MOTIVO_PARES_FORA_DO_FORMATO):
            self.assertEqual(linguagem.ocorrencias_proibidas(motivo), [])


class TesteF9EF7NaFicha(CasoFichaComFalhaNoGate):
    def assert_dex_screener_fora_do_formato(self, corpo: bytes) -> None:
        ficha_id = self.coletar_com_falhas(lambda c: {url_dex_pares(c): (0, lambda url: resposta_http(url, 200, corpo, {"Content-Type": "application/json"}))})
        g1 = self.etapa(ficha_id, "G1")
        self.assertIsNotNone(g1["observed_at"])
        self.assertEqual(g1["brutos"]["n_pares"], comum.sem_dado(gate.MOTIVO_PARES_FORA_DO_FORMATO, g1["source_url"], g1["observed_at"]))
        self.assertEqual(g1["nao_verificado"], [gate.NV_LIQUIDEZ])
        self.assert_fecha_e_entra_no_livro(ficha_id)

    def test_dex_screener_com_200_e_objeto_fora_do_formato_grava_n_pares_sem_dado(self):
        self.assert_dex_screener_fora_do_formato(b'{"erro": "sintetico"}')

    def test_dex_screener_com_200_e_html_grava_n_pares_sem_dado(self):
        self.assert_dex_screener_fora_do_formato(b"<html>verificacao sintetica</html>")

    def test_ficha_md_mostra_o_valor_e_a_prova_do_g5_aprovado_pelo_goplus(self):
        ficha_id = self.coletar_com_falhas(lambda c: {gate.url_sourcify(c.rede, c.endereco): (0, falha_de_status(503))})
        self.rodar(ficha, "render", ficha_id)
        linha_g5 = next(linha for linha in (self.dados / "fichas" / ficha_id / "ficha.md").read_text(encoding="utf-8").splitlines() if linha.startswith("| G5 |"))
        self.assertIn('"is_open_source_goplus":1', linha_g5)
        self.assertIn('"prova_codigo":"goplus is_open_source"', linha_g5)
        self.assertEqual(ficha.brutos_para_exibir({"a": [comum.valor(2, "https://x.example/y", AGORA_PADRAO)], "b": comum.sem_dado("m")}), {"a": [2], "b": comum.sem_dado("m")})


class TesteF10EF11GateConferidoContraOSnapshot(CasoFichaComFalhaNoGate):
    def caminho(self, ficha_id: str, nome: str):
        return self.dados / "fichas" / ficha_id / nome

    def regravar(self, ficha_id: str, nome: str, alterar) -> None:
        caminho = self.caminho(ficha_id, nome)
        dados = comum.ler_json(caminho)
        alterar(dados)
        caminho.write_text(json.dumps(dados, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")

    def falhas_de_validacao(self, ficha_id: str) -> List[str]:
        codigo, saida, erro = executar(validar_ficha, [ficha_id])
        return [linha[2:] for linha in (saida + erro).splitlines() if linha.startswith("- ")]

    def proximo_passo(self, ficha_id: str) -> str:
        codigo, saida, erro = executar(ficha, ["ver", ficha_id])
        linhas = [linha for linha in saida.splitlines() if linha.startswith("Próximo passo: ")]
        self.assertEqual(len(linhas), 1, saida + erro)
        return linhas[0]

    def test_ficha_sem_edicao_passa_no_item_n(self):
        ficha_id = self.coletar_com_falhas(lambda c: {})
        dados = self.ler_ficha(ficha_id)
        self.assertEqual(validar_ficha.checar_gate_do_snapshot(ficha_id, dados), [])
        self.assertEqual(validar_ficha.falhas_que_barram_pelo_gate(ficha_id, dados), [])
        self.assertNotIn("snapshot novo", self.proximo_passo(ficha_id))

    def test_observed_at_posto_a_mao_numa_etapa_que_falhou_e_recusado(self):
        ficha_id = self.coletar_com_falhas(lambda c: {url_dex_pares(c): (0, falha_de_status(503))})

        def preencher(dados: Dict[str, Any]) -> None:
            dados["gate"]["etapas"]["G1"]["observed_at"] = AGORA_PADRAO

        self.regravar(ficha_id, "ficha.json", preencher)
        codigo, falhas = self.fechar(ficha_id)
        self.assertEqual((codigo, falhas), (1, [validar_ficha.MENSAGEM_GATE_DIVERGE_DO_SNAPSHOT]))
        self.assertEqual(self.registrar(ficha_id), ficha.CODIGO_VALIDACAO)
        self.assertIn(validar_ficha.orientacao_da_ficha_barrada(self.ler_ficha(ficha_id)), self.saidas[-1])
        self.assertIn("snapshot novo", self.proximo_passo(ficha_id))
        self.assertFalse(self.caminho(ficha_id, "congelada.json").exists())

    def test_snapshot_editado_junto_com_a_ficha_e_recusado_pelo_hash(self):
        ficha_id = self.coletar_com_falhas(lambda c: {url_dex_pares(c): (0, falha_de_status(503))})

        def preencher(dados: Dict[str, Any]) -> None:
            dados["gate"]["etapas"]["G1"]["observed_at"] = AGORA_PADRAO

        self.regravar(ficha_id, "snapshot.json", preencher)
        snapshot = comum.ler_json(self.caminho(ficha_id, "snapshot.json"))
        self.regravar(ficha_id, "ficha.json", lambda dados: dados.update(gate=ficha.copiar_gate(snapshot)))
        self.assertEqual(self.fechar(ficha_id), (1, [validar_ficha.MENSAGEM_SNAPSHOT_DIVERGE_DO_REGISTRADO]))
        self.assertEqual(self.registrar(ficha_id), ficha.CODIGO_VALIDACAO)

    def test_snapshot_ausente_e_recusado(self):
        ficha_id = self.coletar_com_falhas(lambda c: {})
        self.caminho(ficha_id, "snapshot.json").unlink()
        self.assertEqual(self.fechar(ficha_id), (1, [validar_ficha.MENSAGEM_SNAPSHOT_ILEGIVEL]))
        self.assertIn("snapshot novo", self.proximo_passo(ficha_id))

    def test_recusa_por_outro_item_nao_traz_a_orientacao_de_ficha_barrada(self):
        ficha_id = self.coletar_com_falhas(lambda c: {})
        self.rodar(ficha, "status", ficha_id, "não investigável")
        self.caminho(ficha_id, "ficha.md").unlink()
        self.assertEqual(self.falhas_de_validacao(ficha_id), ["(m) ficha.md ausente: rode ficha.py render"])
        self.assertEqual(self.registrar(ficha_id), ficha.CODIGO_VALIDACAO)
        self.assertNotIn("snapshot novo", self.saidas[-1])
        self.assertNotIn("snapshot novo", self.proximo_passo(ficha_id))

    def test_validar_ficha_mostra_a_orientacao_quando_a_ficha_esta_barrada(self):
        ficha_id = self.coletar_com_falhas(lambda c: {})
        self.regravar(ficha_id, "ficha.json", lambda dados: dados["gate"]["etapas"]["G1"].update(observed_at=None))
        codigo, saida, erro = executar(validar_ficha, [ficha_id])
        self.assertEqual(codigo, ficha.CODIGO_VALIDACAO)
        self.assertIn(validar_ficha.orientacao_da_ficha_barrada(self.ler_ficha(ficha_id)), saida)

    def test_recusa_com_falha_do_gate_e_outra_falha_traz_a_orientacao(self):
        ficha_id = self.coletar_com_falhas(lambda c: {})
        self.rodar(ficha, "status", ficha_id, "não investigável")
        self.regravar(ficha_id, "ficha.json", lambda dados: dados["gate"]["etapas"]["G1"].update(observed_at=None))
        self.caminho(ficha_id, "ficha.md").unlink()
        falhas = self.falhas_de_validacao(ficha_id)
        self.assertIn("(m) ficha.md ausente: rode ficha.py render", falhas)
        self.assertIn(validar_ficha.MENSAGEM_GATE_DIVERGE_DO_SNAPSHOT, falhas)
        self.assertEqual(self.registrar(ficha_id), ficha.CODIGO_VALIDACAO)
        self.assertIn(validar_ficha.orientacao_da_ficha_barrada(self.ler_ficha(ficha_id)), self.saidas[-1])

    def test_snapshot_que_nao_e_objeto_e_ilegivel(self):
        ficha_id = self.coletar_com_falhas(lambda c: {})
        self.caminho(ficha_id, "snapshot.json").write_text("[]", encoding="utf-8")
        self.assertEqual(validar_ficha.checar_gate_do_snapshot(ficha_id, self.ler_ficha(ficha_id)), [validar_ficha.MENSAGEM_SNAPSHOT_ILEGIVEL])

    def test_ficha_registrada_nao_e_reconferida_contra_o_snapshot(self):
        ficha_id = self.coletar_com_falhas(lambda c: {})
        self.assert_fecha_e_entra_no_livro(ficha_id)
        self.caminho(ficha_id, "snapshot.json").unlink()
        self.assertEqual(self.falhas_de_validacao(ficha_id), [])
        self.assertEqual(validar_ficha.falhas_que_barram_pelo_gate(ficha_id, self.ler_ficha(ficha_id)), [])
        passo = self.proximo_passo(ficha_id)
        self.assertIn("ficha registrada no livro", passo)
        self.assertNotIn("snapshot novo", passo)

    def test_texto_invalido_no_gate_nao_derruba_o_ver_nem_a_validacao(self):
        ficha_id = self.coletar_com_falhas(lambda c: {})
        caminho = self.caminho(ficha_id, "ficha.json")
        dados = comum.ler_json(caminho)
        dados["gate"]["etapas"]["G1"]["brutos"]["motivo"] = "\ud800"
        caminho.write_text(json.dumps(dados, ensure_ascii=True, indent=1, sort_keys=True), encoding="utf-8")
        codigo, saida, erro = executar(ficha, ["ver", ficha_id])
        self.assertNotIn("Traceback", erro)
        self.assertIn("snapshot novo", self.proximo_passo(ficha_id))
        self.assertEqual(validar_ficha.checar_gate_do_snapshot(ficha_id, comum.ler_json(caminho)), [validar_ficha.MENSAGEM_GATE_DIVERGE_DO_SNAPSHOT])
        codigo, _saida, erro = executar(validar_ficha, [ficha_id])
        self.assertNotEqual(codigo, 0)
        self.assertNotIn("Traceback", erro)

    def test_so_falha_dentro_do_gate_barra_a_ficha(self):
        ficha_id = self.coletar_com_falhas(lambda c: {})
        dados = self.ler_ficha(ficha_id)
        dados["gate.etapas"] = 5
        falhas = validar_ficha.validar_conteudo(dados, None)
        self.assertIn("(a) número sem source_url e observed_at em gate.etapas", falhas)
        self.assertIsNone(validar_ficha.orientacao_se_barrada(ficha_id, dados, falhas))
        dados["gate"]["source_url"] = "https://api.gopluslabs.io/sintetico"
        dados["gate"]["observed_at"] = "ontem"
        falhas = validar_ficha.validar_conteudo(dados, None) + validar_ficha.checar_gate_do_snapshot(ficha_id, dados)
        self.assertIn("(a) observed_at inválido em gate", falhas)
        self.assertIsNotNone(validar_ficha.orientacao_se_barrada(ficha_id, dados, falhas))
        self.assertIsNone(validar_ficha.orientacao_se_barrada(ficha_id, None, falhas))

    def test_orientacao_cita_o_asset_key_e_nao_tem_vocabulario_proibido(self):
        ficha_id = self.coletar_com_falhas(lambda c: {})
        dados = self.ler_ficha(ficha_id)
        orientacao = validar_ficha.orientacao_da_ficha_barrada(dados)
        self.assertIn(f"snapshot.py coletar {dados['asset_key']}", orientacao)
        self.assertIn("fora do livro", orientacao)
        self.assertEqual(linguagem.ocorrencias_proibidas(orientacao), [])
        self.assertIn("<asset_key>", validar_ficha.orientacao_da_ficha_barrada({}))


class TesteF12CaminhoEstrutural(unittest.TestCase):
    def test_chave_com_colchete_sob_campo_de_hash_nao_herda_a_dispensa(self):
        falhas = validar_ficha.checar_segredos({"sha256": {"[k]": "0x" + HEX64}}, None)
        self.assertEqual(len(falhas), 1)
        self.assertTrue(falhas[0].startswith("(i) possível segredo em sha256.[k] "), falhas)

    def test_item_de_lista_sob_campo_de_hash_continua_dispensado(self):
        self.assertEqual(validar_ficha.checar_segredos({"sha256": ["0x" + HEX64]}, None), [])
        self.assertEqual(validar_ficha.checar_segredos({"arquivo_sha256": HEX64}, None), [])

    def test_caminho_mostra_indice_e_chave_com_colchete_de_formas_diferentes(self):
        self.assertEqual(validar_ficha.caminho_texto(("a", 0, "b")), "a[0].b")
        self.assertEqual(validar_ficha.caminho_texto(("a", "[0]", "b")), "a.[0].b")
        self.assertEqual(validar_ficha.chave_final(("a", "[0]")), "[0]")
        self.assertEqual(validar_ficha.chave_final(("a", 0)), "a")
        self.assertEqual(validar_ficha.caminho_texto(()), "(raiz)")

    def test_chave_de_par_com_colchete_nao_vale_como_id_de_par(self):
        falhas = validar_ficha.checar_segredos({"endereco_par": {"[0]": "0x" + HEX64}}, None)
        self.assertEqual(len(falhas), 1)
        self.assertEqual(validar_ficha.checar_segredos({"endereco_par": "0x" + HEX64}, None), [])

    def test_vocabulario_em_chave_com_colchete_sob_texto_de_terceiros_continua_citado(self):
        self.assertEqual(validar_ficha.checar_vocabulario({"brutos": {"[x]": "comprar"}}, None), [])


class TesteG3lCorpoDoRedirecionamentoComDestinoInvalido(SemRedeReal, apoio.CasoComDados):
    URL = "https://api.gopluslabs.io/api/v1/token_security/1?contract_addresses=0x" + "ab" * 20

    def redirecionar(self, location: str, codigo: int = 302):
        corpo = json.dumps({"code": http_util.CODIGO_LIMITE_GOPLUS, "message": "limite sintetico"}).encode("utf-8")

        def responder(pedido):
            return resposta_http(pedido.full_url, codigo, corpo, {"Location": location, "Content-Length": str(len(corpo)), "Content-Type": "application/json"})

        return responder

    def test_marca_de_limite_no_corpo_do_destino_invalido_nao_vira_limite(self):
        cliente, rede = cliente_com_cabecalhos({self.URL: self.redirecionar(LOCATION_MALFORMADO)})
        with self.assertRaises(http_util.ErroHttp) as contexto:
            cliente.get_json(self.URL)
        self.assertIs(type(contexto.exception), http_util.ErroHttp)
        self.assertEqual((contexto.exception.status, contexto.exception.detalhe), (302, DETALHE_FIXO))
        estatistica = cliente.estatisticas()["api.gopluslabs.io"]
        self.assertEqual((estatistica["chamadas"], estatistica["erros"], estatistica["limites_4029"], estatistica["parado"]), (1, 1, 0, False))
        self.assertEqual(rede.pedidos, [self.URL])

    def test_marca_de_limite_no_302_para_outro_host_da_allowlist_conta_como_limite(self):
        cliente, rede = cliente_com_cabecalhos({self.URL: self.redirecionar("https://api.honeypot.is/v2/desvio-sintetico")})
        with self.assertRaises(http_util.HostParado):
            cliente.get_json(self.URL)
        self.assertGreater(cliente.estatisticas()["api.gopluslabs.io"]["limites_4029"], 0)


    def test_308_com_destino_invalido_segue_o_urllib_da_versao(self):
        cliente, _rede = cliente_com_cabecalhos({self.URL: self.redirecionar(LOCATION_MALFORMADO, 308)})
        if hasattr(urllib.request.HTTPRedirectHandler, "http_error_308"):
            with self.assertRaises(http_util.ErroHttp) as contexto:
                cliente.get_json(self.URL)
            self.assertIs(type(contexto.exception), http_util.ErroHttp)
            self.assertEqual((contexto.exception.status, contexto.exception.detalhe), (308, DETALHE_FIXO))
            self.assertEqual(cliente.estatisticas()["api.gopluslabs.io"]["limites_4029"], 0)
        else:
            with self.assertRaises(http_util.HostParado):
                cliente.get_json(self.URL)
            self.assertGreater(cliente.estatisticas()["api.gopluslabs.io"]["limites_4029"], 0)


class TesteDocumentacaoDaRodada10(unittest.TestCase):
    def test_referencia_da_g3j_documenta_a_g3l(self):
        referencia = linha_que_comeca_com(apoio.RAIZ_SKILL / "references" / "descoberta.md", INICIO_G3J_NA_REFERENCIA)
        skill = linha_que_comeca_com(apoio.RAIZ_SKILL / "SKILL.md", INICIO_G3J_NA_SKILL)
        self.assertIn("O corpo desse redirecionamento não é lido", referencia)
        self.assertIn("(G3l)", referencia)
        self.assertIn("**G3l**", skill)
        self.assertIn("no 3.9, o 308, com Location malformado ou não", referencia)
        self.assertIn("pela mensagem de limite", referencia)
        self.assertIn("inclusive o 308 no 3.9", skill)
        for texto in (referencia, skill):
            self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])

    def test_ficha_md_e_skill_descrevem_f7_a_f12(self):
        ficha_md = apoio.RAIZ_SKILL / "references" / "ficha.md"
        valores = linha_que_comeca_com(ficha_md, INICIO_VALORES_RASTREAVEIS)
        item_n = linha_que_comeca_com(ficha_md, INICIO_ITEM_N)
        skill = linha_que_comeca_com(apoio.RAIZ_SKILL / "SKILL.md", INICIO_FICHA_E_LIVRO_NA_SKILL)
        fechar = linha_que_comeca_com(apoio.RAIZ_SKILL / "SKILL.md", INICIO_FECHAR_NA_SKILL)
        self.assertIn(f"`{gate.MOTIVO_PARES_SEM_RESPOSTA}`", valores)
        self.assertIn("(F11)", valores)
        self.assertIn("(F10)", item_n)
        self.assertIn("não prova integridade", item_n)
        self.assertIn("Ficha registrada não é reconferida", item_n)
        self.assertIn(f"`{gate.MOTIVO_PARES_FORA_DO_FORMATO}`", valores)
        for marca in ("**F7**", "**F8**", "**F9**", "**F10**", "**F11**", "**F12**"):
            self.assertIn(marca, skill)
        self.assertIn("snapshot novo", fechar)
        for texto in (valores, item_n, skill, fechar):
            self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])


if __name__ == "__main__":
    unittest.main()
