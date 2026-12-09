from __future__ import annotations

import contextlib
import io
import unittest
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

from apoio import RAIZ_SKILL
from test_decisoes_integracao_c import falha_e_depois_responde, limites_seguidos, sourcify_404_na_rede, trocar_goplus
from test_descobrir import BaseDescoberta, manifesto_ponta_a_ponta
from test_gate import ClienteRegistrador, par_dex
from test_integracao import CasoIntegracao, cenario_lp_v2_unico, executar

import comum
import descobrir
import ficha
import gate
import http_util
import linguagem
import protocolo as protocolo_descoberta
import validar_ficha
import verificar_funil

GOPLUS = "api.gopluslabs.io"
HONEYPOT = "api.honeypot.is"
SOURCIFY = "sourcify.dev"
DEXSCREENER = "api.dexscreener.com"
ROTA_DE_ORDENS = DEXSCREENER + "/orders"
MOTIVO_ORDENS_PARADAS = "ordens pagas indisponíveis: HostParado"
ERRO_HTTP_DA_ALLOWLIST = {"tipo": "HostNaoPermitido", "status": None, "detalhe": None}
ORCAMENTO_GOPLUS_DO_PROTOCOLO = 25
VALORES_ANTERIORES = ("consistencia_pelo_limite_do_top_n", "rede_derivados_de_rede_e_goplus_code_2_ou_5000")
REGRA_DA_POEIRA = "vai sempre para o M4 pela lista curta (M4e)"
ENDERECO_PAR_V3_MAIOR = "0x" + "3c" * 20
LIMITE_TEXTO_NA_COPIA_DA_FICHA = 160


def trocar_respostas(respostas: List[Dict[str, Any]], prefixo: str, trocar: Callable[[Dict[str, Any]], Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [trocar(resposta) if resposta["url"].startswith(prefixo) else resposta for resposta in respostas]


def sourcify_com_limites_seguidos(respostas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return trocar_respostas(respostas, f"https://{SOURCIFY}/", lambda resposta: dict(resposta, sequencia=limites_seguidos(resposta["dados"])))


def goplus_sem_codigo_aberto(respostas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    def trocar(resposta: Dict[str, Any]) -> Dict[str, Any]:
        envelope = dict(resposta["dados"])
        envelope["result"] = {endereco: dict(campos, is_open_source="0") for endereco, campos in envelope["result"].items()}
        return dict(resposta, dados=envelope)

    return trocar_respostas(respostas, f"https://{GOPLUS}/", trocar)


class TesteEstagioGateComHostForaDaAllowlist(BaseDescoberta):
    def setUp(self) -> None:
        super().setUp()
        self.protocolo = protocolo_descoberta.carregar()[0]

    def manifesto(self, ajustar: Callable[[List[Dict[str, Any]]], List[Dict[str, Any]]] = lambda respostas: respostas) -> Path:
        return self.criar_fixtures(ajustar(manifesto_ponta_a_ponta(self.protocolo)))

    def rodar_sem_hosts(self, fixtures: Path, *bloqueados: str) -> Tuple[str, List[ClienteRegistrador]]:
        criados: List[ClienteRegistrador] = []

        def fabrica() -> ClienteRegistrador:
            criados.append(ClienteRegistrador(offline=True, fixtures=fixtures, hosts_permitidos=http_util.HOSTS_DESCOBERTA - set(bloqueados)))
            return criados[-1]

        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = descobrir.main(["tudo", "--offline", "--fixtures", str(fixtures)], fabrica_cliente=fabrica)
        self.assertEqual(codigo, 0, saida.getvalue())
        self.assertEqual(linguagem.ocorrencias_proibidas(saida.getvalue()), [])
        return saida.getvalue(), criados

    def fila_por_rede(self, gate_ck: Dict[str, Any]) -> Dict[str, str]:
        return {comum.separar_asset_key(chave)[0]: chave for chave in gate_ck["fila"]}

    def assert_falha_de_allowlist(self, etapa: Dict[str, Any]) -> None:
        self.assertEqual(etapa["nao_verificado"], [gate.NV_HOST_NAO_PERMITIDO])
        self.assertEqual(etapa["brutos"]["erro"], gate.ERRO_HOST_FORA_DA_ALLOWLIST)
        self.assertEqual(etapa["brutos"]["erro_http"], ERRO_HTTP_DA_ALLOWLIST)

    def assert_sem_reavaliacao(self, run_id: str, gate_ck: Dict[str, Any]) -> None:
        self.assertEqual((gate_ck["reavaliados"], gate_ck["recuperados"], gate_ck["nao_reavaliados"]), ([], [], {}))
        for chave in gate_ck["fila"]:
            resultado = gate_ck["resultados"][chave]
            self.assertNotIn("tentativa_anterior", resultado)
            self.assertNotIn("reavaliacao", resultado)
            self.assertIs(descobrir.nv_reavaliavel(resultado), False)
            self.assertNotIn(gate.NV_HOST_NAO_PERMITIDO, resultado["nv_transitorios"])
        contagens = descobrir.registro_estagio(self.execucoes(), run_id, "gate")["contagens"]
        self.assertEqual((contagens["reavaliados"], contagens["recuperados"]), (0, 0))
        ok, erros = verificar_funil.verificar(run_id)
        self.assertTrue(ok, erros)

    def test_goplus_e_honeypot_fora_da_allowlist_nao_sao_reavaliados_nem_gastam_orcamento(self):
        saida, criados = self.rodar_sem_hosts(self.manifesto(), GOPLUS, HONEYPOT)
        run_id = self.ultima_run()
        gate_ck = descobrir.ler_checkpoint(run_id, "gate.json")
        fila = self.fila_por_rede(gate_ck)
        self.assertEqual(set(fila), {"arbitrum", "base"})
        for rede, chave in fila.items():
            with self.subTest(rede=rede):
                resultado = gate_ck["resultados"][chave]
                self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO)
                self.assertEqual(resultado["vetos"], [])
                self.assertEqual(resultado["nao_verificado"], [gate.NV_HOST_NAO_PERMITIDO])
                self.assertEqual(resultado["nv_transitorios"], {})
                self.assertIs(descobrir.tem_falha_de_rede(resultado), False)
                self.assert_falha_de_allowlist(resultado["etapas"]["G3"])
                self.assertEqual(resultado["etapas"]["G5"]["estado"], gate.ESTADO_OK)
        self.assert_falha_de_allowlist(gate_ck["resultados"][fila["base"]]["etapas"]["G4"])
        self.assertIn(gate.ROTULO_SEM_COBERTURA_HONEYPOT, gate_ck["resultados"][fila["arbitrum"]]["etapas"]["G4"]["rotulos"])
        self.assertEqual(gate_ck["orcamento_restante"]["goplus"], ORCAMENTO_GOPLUS_DO_PROTOCOLO)
        self.assertEqual(len(criados), 1)
        self.assertTrue({GOPLUS, HONEYPOT}.isdisjoint(criados[0].hosts_usados()), criados[0].hosts_usados())
        self.assertEqual(descobrir.registro_estagio(self.execucoes(), run_id, "gate")["hosts_parados"], [])
        self.assertIn(descobrir.TEXTO_NENHUM, saida)
        self.assertIn("reavaliados por falha transitória: 0, recuperados: 0", saida)
        self.assertNotIn("sem reavaliação por", saida)
        self.assert_sem_reavaliacao(run_id, gate_ck)

    def test_goplus_fora_da_allowlist_nao_deriva_nv_sourcify_reavaliavel(self):
        self.rodar_sem_hosts(self.manifesto(lambda respostas: sourcify_404_na_rede(respostas, "base")), GOPLUS)
        run_id = self.ultima_run()
        gate_ck = descobrir.ler_checkpoint(run_id, "gate.json")
        resultado = gate_ck["resultados"][self.fila_por_rede(gate_ck)["base"]]
        self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_SOURCIFY, gate.NV_HOST_NAO_PERMITIDO]))
        self.assertEqual(resultado["nv_transitorios"], {})
        self.assertEqual(resultado["etapas"]["G4"]["estado"], gate.ESTADO_OK)
        self.assert_sem_reavaliacao(run_id, gate_ck)

    def test_host_parado_relevante_nao_poe_em_nao_reavaliados_o_token_fora_da_allowlist(self):
        self.rodar_sem_hosts(self.manifesto(lambda respostas: goplus_sem_codigo_aberto(sourcify_com_limites_seguidos(respostas))))
        controle_run = self.ultima_run()
        controle = descobrir.ler_checkpoint(controle_run, "gate.json")
        self.assertEqual(controle["nao_reavaliados"], {chave: descobrir.MOTIVO_HOST_PARADO + SOURCIFY for chave in controle["fila"]})
        for chave in controle["fila"]:
            self.assertEqual(controle["resultados"][chave]["nv_transitorios"], {gate.NV_SOURCIFY: gate.ORIGEM_SOURCIFY_SEM_RESPOSTA_POR_REDE})
        self.trocar_pasta_dados()
        self.rodar_sem_hosts(self.manifesto(sourcify_com_limites_seguidos), GOPLUS)
        run_id = self.ultima_run()
        gate_ck = descobrir.ler_checkpoint(run_id, "gate.json")
        self.assertIn(SOURCIFY, descobrir.registro_estagio(self.execucoes(), run_id, "gate")["hosts_parados"])
        for chave in gate_ck["fila"]:
            with self.subTest(chave=chave):
                resultado = gate_ck["resultados"][chave]
                self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_SOURCIFY, gate.NV_HOST_NAO_PERMITIDO]))
                self.assertEqual(resultado["nv_transitorios"], {gate.NV_SOURCIFY: gate.ORIGEM_SOURCIFY_SEM_RESPOSTA_POR_REDE})
        self.assert_sem_reavaliacao(run_id, gate_ck)


def ordens_com_limites_seguidos(respostas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return trocar_respostas(respostas, f"https://{ROTA_DE_ORDENS}/", lambda resposta: dict(resposta, sequencia=limites_seguidos(resposta["dados"])))


def goplus_falha_so_na_rede(rede: str) -> Callable[[List[Dict[str, Any]]], List[Dict[str, Any]]]:
    trecho = f"/token_security/{comum.REDES[rede]['goplus']}?"

    def ajustar(respostas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        falhas = trocar_goplus([resposta for resposta in respostas if trecho in resposta["url"]], falha_e_depois_responde)
        return [resposta for resposta in respostas if trecho not in resposta["url"]] + falhas

    return ajustar


class TesteRotaDeOrdensParadaNaG3d(BaseDescoberta):
    def test_parada_das_ordens_nao_conta_na_g3d_e_a_promocao_fica_sem_dado_ate_o_fim_da_run(self):
        fixtures = self.criar_fixtures(goplus_falha_so_na_rede("base")(ordens_com_limites_seguidos(manifesto_ponta_a_ponta(protocolo_descoberta.carregar()[0]))))
        criados: List[ClienteRegistrador] = []

        def fabrica() -> ClienteRegistrador:
            criados.append(ClienteRegistrador(offline=True, fixtures=fixtures, hosts_permitidos=http_util.HOSTS_DESCOBERTA))
            return criados[-1]

        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = descobrir.main(["tudo", "--offline", "--fixtures", str(fixtures)], fabrica_cliente=fabrica)
        self.assertEqual(codigo, 0, saida.getvalue())
        run_id = self.ultima_run()
        gate_ck = descobrir.ler_checkpoint(run_id, "gate.json")
        fila = {comum.separar_asset_key(chave)[0]: chave for chave in gate_ck["fila"]}
        self.assertEqual(list(fila), ["arbitrum", "base"])
        self.assertEqual(gate_ck["reavaliados"], [fila["base"]])
        self.assertEqual(gate_ck["recuperados"], [fila["base"]])
        self.assertEqual(gate_ck["nao_reavaliados"], {})
        reavaliado = gate_ck["resultados"][fila["base"]]
        self.assertEqual(reavaliado["tentativa_anterior"]["nao_verificado"], [gate.NV_ERRO_REDE])
        self.assertIn(ROTA_DE_ORDENS, reavaliado["reavaliacao"]["hosts_parados_no_processo"])
        self.assertIn(ROTA_DE_ORDENS, descobrir.registro_estagio(self.execucoes(), run_id, "gate")["hosts_parados"])
        for rede, chave in fila.items():
            with self.subTest(rede=rede):
                self.assertEqual(gate_ck["resultados"][chave]["veredito"], gate.VEREDITO_APROVADO, gate_ck["resultados"][chave]["nao_verificado"])
                promocao = gate_ck["promocao_paga"][chave]
                self.assertTrue(comum.eh_sem_dado(promocao), promocao)
                self.assertEqual(promocao["motivo"], MOTIVO_ORDENS_PARADAS)
        self.assertEqual(len(criados), 1)
        self.assertEqual(criados[0].estatisticas()[DEXSCREENER]["limites_429"], 2)
        self.assertEqual(criados[0].estatisticas()[DEXSCREENER]["parado"], False)
        self.assertEqual(sum(1 for _metodo, url in criados[0].pedidos if url.startswith(f"https://{ROTA_DE_ORDENS}/")), 2)
        cartoes = comum.ler_json(descobrir.caminho_run(run_id, "resumo_llm.json"))["cartoes"]
        self.assertEqual({cartao["asset_key"]: cartao["promocao_paga"] for cartao in cartoes}, {chave: "sem dado" for chave in fila.values()})
        self.assertEqual(linguagem.ocorrencias_proibidas(saida.getvalue()), [])
        ok, erros = verificar_funil.verificar(run_id)
        self.assertTrue(ok, erros)


def cenario_com_v2_menor_par(sufixo: str, simbolo: str, nome: str, fixture_lp: str) -> Any:
    cenario = cenario_lp_v2_unico(sufixo, simbolo, nome, fixture_lp)
    cenario.pares_brutos.insert(0, par_dex("ethereum", cenario.endereco, ENDERECO_PAR_V3_MAIOR, versao="v3", liq_cotacao=500.0, simbolo=simbolo, nome=nome))
    return cenario


class TesteM4eEM4fAteAFicha(CasoIntegracao):
    def setUp(self) -> None:
        super().setUp()
        self.rodar(ficha, "config", "--ordem-usd", "500", "--limite-perda-pct", "50")

    def iniciar(self, cenario: Any) -> Tuple[str, Dict[str, Any], Dict[str, Any]]:
        ficha_id = self.iniciar_ficha(cenario)
        documento = self.ler_ficha(ficha_id)
        return ficha_id, documento, documento["gate"]["etapas"]["G3"]["brutos"]

    def motivo_no_snapshot(self, ficha_id: str) -> str:
        registro = comum.ler_json(self.dados / "fichas" / ficha_id / "snapshot.json")
        return registro["gate"]["etapas"]["G3"]["brutos"]["lp_v2_sem_avaliacao"]["motivo"]

    def assert_motivo(self, ficha_id: str, brutos: Dict[str, Any], razao: str, motivo_do_par: str) -> None:
        self.assertEqual(self.motivo_no_snapshot(ficha_id), f"{gate.MOTIVO_LP_NAO_AVALIADO} ({razao}); {motivo_do_par}")
        copia = brutos["lp_v2_sem_avaliacao"]["motivo"]
        self.assertTrue(copia.startswith(f"{gate.MOTIVO_LP_NAO_AVALIADO} ({razao[:60]}"), copia)
        self.assertLessEqual(len(copia), LIMITE_TEXTO_NA_COPIA_DA_FICHA)

    def fechar_rascunho(self, ficha_id: str) -> None:
        self.rodar(ficha, "render", ficha_id)
        codigo, saida, erro = executar(validar_ficha, [ficha_id])
        self.assertEqual(codigo, 0, saida + erro)
        self.assert_saidas_sem_vocabulario_proibido()

    def assert_m4_com_v2_maior_e_explicavel_na_ficha(self, ficha_id: str, documento: Dict[str, Any], brutos: Dict[str, Any], motivo_esperado: str) -> None:
        resultado_gate = documento["gate"]
        self.assertEqual(resultado_gate["veredito"], gate.VEREDITO_NAO_VERIFICADO)
        self.assertEqual((resultado_gate["vetos"], resultado_gate["nao_verificado"]), ([], [gate.NV_GOPLUS_CAMPOS_NULOS]))
        self.assertNotIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, resultado_gate["rotulos"])
        self.assertEqual(brutos["campos_nulos"], ["lp_holders"])
        self.assertIs(brutos["lp_v2_sem_avaliacao"]["v2_maior_par"], True)
        self.assert_motivo(ficha_id, brutos, motivo_esperado, gate.MOTIVO_LP_V2_MAIOR_PAR)
        self.assertEqual(ficha.checagens_que_nao_rodaram(resultado_gate), [])
        self.assertEqual(ficha.pendencias_gate(documento), [gate.NV_GOPLUS_CAMPOS_NULOS])
        faltas = ficha.requisitos_tese_faltantes(documento)
        self.assertIn("flag do gate sem explicação: " + gate.NV_GOPLUS_CAMPOS_NULOS, faltas)
        self.assertFalse(any("explicação não resolve" in falta for falta in faltas), faltas)
        explicacao = {gate.NV_GOPLUS_CAMPOS_NULOS: "Lista de holders de LP do GoPlus inconsistente com lp_holder_count; LP conferido à parte."}
        self.rodar(ficha, "definir", ficha_id, "explicacoes_gate", self.arquivo("explicacoes.json", explicacao))
        self.assertEqual(ficha.pendencias_gate(self.ler_ficha(ficha_id)), [])
        saida, erro = self.rodar(ficha, "status", ficha_id, "tese", esperado=1)
        self.assertNotIn("flag crítica do gate sem explicação", saida + erro)
        self.assertEqual(self.ler_ficha(ficha_id)["status"], ficha.STATUS_RASCUNHO)
        self.fechar_rascunho(ficha_id)

    def test_m4e_entrada_destravada_sozinha_com_3509_holders_vai_para_o_m4_ate_a_ficha(self):
        ficha_id, documento, brutos = self.iniciar(cenario_lp_v2_unico("a8", "LPCU", "Lista Curta Sintetica", "goplus_lp_v2_destravada_sozinha_top_n.json"))
        cobertura = brutos["lp_v2_cobertura_fungivel"]
        self.assertEqual((cobertura["caso"], cobertura["n_fungiveis"], cobertura["total_lp_holders"], cobertura["tamanho_top_n"]), (gate.CASO_LP_TOP_N, 1, 3509, 10))
        self.assertAlmostEqual(cobertura["teto_pct"], 3509.0, places=6)
        self.assertAlmostEqual(cobertura["maximo_fora_pct"], 1.0, places=9)
        self.assertEqual((cobertura["atinge_minimo"], cobertura["maximo_fora_atinge_limite_destravado"], cobertura["soma_acima_do_maximo"]), (True, False, False))
        self.assertEqual((cobertura["lista_curta"], cobertura["avaliado"], cobertura["efeito"]), (True, False, gate.NV_GOPLUS_CAMPOS_NULOS))
        self.assertNotIn(gate.MOTIVO_LP_SEM_NFT_POR_CASO[gate.CASO_LP_TOP_N], self.motivo_no_snapshot(ficha_id))
        self.assert_m4_com_v2_maior_e_explicavel_na_ficha(ficha_id, documento, brutos, gate.MOTIVO_LP_SEM_NFT_LISTA_CURTA)

    def test_m4e_com_v2_menor_par_a_ficha_leva_o_rotulo_sem_pendencia(self):
        ficha_id, documento, brutos = self.iniciar(cenario_com_v2_menor_par("b9", "LPRT", "Rotulo Sintetico", "goplus_lp_v2_destravada_sozinha_top_n.json"))
        resultado_gate = documento["gate"]
        self.assertEqual(resultado_gate["veredito"], gate.VEREDITO_APROVADO, resultado_gate["nao_verificado"])
        self.assertIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, resultado_gate["rotulos"])
        self.assertIs(brutos["lp_v2_cobertura_fungivel"]["lista_curta"], True)
        self.assertEqual(brutos["lp_v2_cobertura_fungivel"]["efeito"], gate.ROTULO_LP_V2_SEM_AVALIACAO)
        self.assertIs(brutos["lp_v2_sem_avaliacao"]["v2_maior_par"], False)
        self.assert_motivo(ficha_id, brutos, gate.MOTIVO_LP_SEM_NFT_LISTA_CURTA, gate.MOTIVO_LP_V2_MENOR)
        self.assertEqual(ficha.pendencias_gate(documento), [])
        self.fechar_rascunho(ficha_id)
        self.assertIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, (self.dados / "fichas" / ficha_id / "ficha.md").read_text(encoding="utf-8"))

    def test_m4f_soma_acima_de_101_vai_para_o_m4_nos_casos_b_e_c_ate_a_ficha(self):
        casos = {
            "lista completa": ("c1", "LPSC", "Soma Completa Sintetica", "goplus_lp_v2_soma_acima_lista_completa.json", gate.CASO_LP_LISTA_COMPLETA, 2, 2),
            "top n cheia": ("d3", "LPST", "Soma Topn Sintetica", "goplus_lp_v2_soma_acima_top_n.json", gate.CASO_LP_TOP_N, 10, 50),
        }
        for nome, (sufixo, simbolo, nome_token, fixture_lp, caso, n_listados, total) in casos.items():
            with self.subTest(nome):
                ficha_id, documento, brutos = self.iniciar(cenario_lp_v2_unico(sufixo, simbolo, nome_token, fixture_lp))
                cobertura = brutos["lp_v2_cobertura_fungivel"]
                self.assertEqual((cobertura["caso"], cobertura["n_fungiveis"], cobertura["total_lp_holders"]), (caso, n_listados, total))
                self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 105.0, places=9)
                self.assertAlmostEqual(cobertura["maximo_pct"], 101.0, places=9)
                self.assertEqual((cobertura["soma_acima_do_maximo"], cobertura["atinge_minimo"], cobertura["avaliado"]), (True, True, False))
                if caso == gate.CASO_LP_TOP_N:
                    self.assertIs(cobertura["lista_curta"], False)
                    self.assertEqual(cobertura["maximo_fora_pct"], 0.0)
                    self.assertIs(cobertura["maximo_fora_atinge_limite_destravado"], False)
                else:
                    self.assertIsNone(cobertura["lista_curta"])
                self.assert_m4_com_v2_maior_e_explicavel_na_ficha(ficha_id, documento, brutos, gate.MOTIVO_LP_SEM_NFT_SOMA_ACIMA)

    def test_m4f_soma_exatamente_101_continua_avaliada_ate_a_ficha(self):
        ficha_id, documento, brutos = self.iniciar(cenario_lp_v2_unico("e5", "LPLM", "Limite Sintetico", "goplus_lp_v2_soma_no_limite_lista_completa.json"))
        cobertura = brutos["lp_v2_cobertura_fungivel"]
        self.assertEqual(documento["gate"]["veredito"], gate.VEREDITO_APROVADO, documento["gate"]["nao_verificado"])
        self.assertNotIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, documento["gate"]["rotulos"])
        self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 101.0, places=9)
        self.assertEqual((cobertura["caso"], cobertura["soma_acima_do_maximo"], cobertura["avaliado"]), (gate.CASO_LP_LISTA_COMPLETA, False, True))
        self.assertEqual(cobertura["efeito"], gate.EFEITO_LP_AVALIADO_PELOS_FUNGIVEIS)
        self.assertNotIn("lp_v2_sem_avaliacao", brutos)
        self.assertEqual(ficha.pendencias_gate(documento), [])
        self.fechar_rascunho(ficha_id)


class TesteDocumentacaoDasRegrasNovas(unittest.TestCase):
    def test_skill_e_referencias_citam_os_valores_do_protocolo(self):
        gate_protocolo = protocolo_descoberta.carregar()[0]["gate"]
        textos = {nome: (RAIZ_SKILL / nome).read_text(encoding="utf-8") for nome in ("SKILL.md", "references/descoberta.md", "references/ficha.md")}
        for nome in ("SKILL.md", "references/descoberta.md"):
            with self.subTest(nome):
                texto = textos[nome]
                for chave in ("lp_cobertura_sem_nft", "nv_reavaliaveis"):
                    self.assertEqual(gate_protocolo[chave], gate.REGRAS_DE_TEXTO_DO_GATE[chave])
                    self.assertIn(f"`gate.{chave} = {gate_protocolo[chave]}`", texto)
                self.assertIn(f"`gate.lp_holders_top_n` = {gate_protocolo['lp_holders_top_n']}", texto)
                for antigo in VALORES_ANTERIORES:
                    self.assertNotIn(f"= {antigo}`", texto)
        for nome, texto in textos.items():
            with self.subTest(nome):
                self.assertIn(gate.NV_HOST_NAO_PERMITIDO, texto)
                self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])
        self.assertIn(REGRA_DA_POEIRA, textos["references/descoberta.md"])
        self.assertIn(ROTA_DE_ORDENS, textos["references/descoberta.md"])


if __name__ == "__main__":
    unittest.main()
