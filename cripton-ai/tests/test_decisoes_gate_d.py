from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Tuple

from test_decisoes_gate import REMOVER, protocolo_com
from test_decisoes_gate_c import (
    LISTA_TIPO_VIN,
    CasoGateC,
    cenario_lp,
    cenario_sem,
    destravada,
    lista_tipo_vin,
    queimada,
    sourcify_nao_verificado,
    travada,
    url_goplus,
    url_honeypot,
)
from test_decisoes_integracao import ClienteProibido, protocolo_alterado
from test_decisoes_reavaliacao import APROVADO, BaseReavaliacao, CenarioReavaliacao, falha
from test_descobrir import sinal_rank_correto
from test_gate import PROTOCOLO, Cenario, ClienteRegistrador

import descobrir
import ficha
import gate
import http_util
import linguagem
import snapshot
import verificar_funil

NV_HOST_NAO_PERMITIDO = "NV_HOST_NAO_PERMITIDO"
REGRA_SEM_NFT = "consistencia_top_n_lista_cheia_e_soma_ate_100_mais_tolerancia"
REGRA_NV_REAVALIAVEIS = "rede_sem_allowlist_derivados_de_rede_e_goplus_code_2_ou_5000"
VALORES_ANTERIORES = {
    "lp_cobertura_sem_nft": "consistencia_pelo_limite_do_top_n",
    "nv_reavaliaveis": "rede_derivados_de_rede_e_goplus_code_2_ou_5000",
}
TRECHO_LISTA_CURTA = "tem menos entradas que lp_holders_top_n"
TRECHO_SOMA_ACIMA = "a soma passa de 100 mais lp_lista_tolerancia_pct"
TRECHO_TETO_ANTIGO = "sem posição NFT, a lista fica inconsistente com lp_holder_count"
ASSET_KEY_SNAPSHOT = "arbitrum:0x" + "ab" * 20


def recusa_goplus(cenario: Cenario) -> http_util.HostNaoPermitido:
    return http_util.HostNaoPermitido("host fora da allowlist deste comando: api.gopluslabs.io")


def recusa_honeypot(cenario: Cenario) -> http_util.HostNaoPermitido:
    return http_util.HostNaoPermitido("host fora da allowlist deste comando: api.honeypot.is")


def nove_entradas_de_dez_por_cento() -> List[Dict[str, Any]]:
    return [destravada(indice, "0.1") for indice in range(9)]


def dez_entradas_com_a_ultima(percent_da_ultima: str) -> List[Dict[str, Any]]:
    return [destravada(indice, "0.1") for indice in range(9)] + [travada(9, percent_da_ultima)]


class CasoGateD(CasoGateC):
    def motivo(self, resultado: Dict[str, Any]) -> str:
        return resultado["etapas"]["G3"]["brutos"]["lp_v2_sem_avaliacao"]["motivo"]


class TesteM4eListaCurtaNoTopN(CasoGateD):
    def test_entrada_destravada_sozinha_com_muitos_holders_vai_para_o_m4(self):
        for total in (3509, "3509", 50000):
            with self.subTest(total=total):
                resultado = self.rodar(cenario_lp([destravada(1, "0.01")], total=total))
                cobertura = self.cobertura(resultado)
                self.assertEqual(cobertura["caso"], gate.CASO_LP_TOP_N)
                self.assertIs(cobertura["atinge_minimo"], True)
                self.assertIs(cobertura["maximo_fora_atinge_limite_destravado"], False)
                self.assertIs(cobertura["lista_curta"], True)
                self.assertEqual(cobertura["tamanho_top_n"], 10)
                self.assertGreater(cobertura["teto_pct"], 99.0)
                self.assert_caminho_m4(resultado)
                self.assertIn(TRECHO_LISTA_CURTA, self.motivo(resultado))

    def test_nove_entradas_com_total_cinquenta_vai_para_o_m4(self):
        resultado = self.rodar(cenario_lp(nove_entradas_de_dez_por_cento(), total=50))
        cobertura = self.cobertura(resultado)
        self.assertEqual((cobertura["caso"], cobertura["n_fungiveis"], cobertura["total_lp_holders"]), (gate.CASO_LP_TOP_N, 9, 50))
        self.assertAlmostEqual(cobertura["teto_pct"], 90.0 + 41 * 10.0, places=9)
        self.assertAlmostEqual(cobertura["maximo_fora_pct"], 10.0, places=9)
        self.assertIs(cobertura["atinge_minimo"], True)
        self.assertIs(cobertura["lista_curta"], True)
        self.assert_caminho_m4(resultado)

    def test_dez_entradas_no_formato_da_vin_continuam_avaliadas(self):
        self.assertEqual(len(LISTA_TIPO_VIN), 10)
        resultado = self.rodar(cenario_lp(lista_tipo_vin(), total=3509))
        cobertura = self.cobertura(resultado)
        self.assert_avaliada(resultado)
        self.assertEqual(cobertura["caso"], gate.CASO_LP_TOP_N)
        self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 8.1, places=9)
        self.assertIs(cobertura["lista_curta"], False)
        self.assertIs(cobertura["soma_acima_do_maximo"], False)

    def test_total_igual_a_n_com_menos_de_dez_continua_no_caso_b(self):
        casos = {
            "duas entradas": ([queimada("0.6"), travada(1, "0.4")], 2),
            "nove entradas": ([destravada(indice, "0.11") for indice in range(9)], 9),
            "uma entrada": ([queimada("1")], 1),
        }
        for nome, (lista, total) in casos.items():
            with self.subTest(nome):
                resultado = self.rodar(cenario_lp(lista, total=total))
                cobertura = self.cobertura(resultado)
                self.assertEqual(cobertura["caso"], gate.CASO_LP_LISTA_COMPLETA)
                self.assertIsNone(cobertura["lista_curta"])
                self.assert_avaliada(resultado)

    def test_total_desconhecido_com_lista_curta_nao_usa_o_top_n(self):
        resultado = self.rodar(cenario_lp([queimada("0.6"), travada(1, "0.4")], total=REMOVER))
        cobertura = self.cobertura(resultado)
        self.assertEqual(cobertura["caso"], gate.CASO_LP_TOTAL_DESCONHECIDO)
        self.assertIsNone(cobertura["lista_curta"])
        self.assert_avaliada(resultado)

    def test_com_v2_menor_par_a_lista_curta_ganha_o_rotulo(self):
        resultado = self.rodar(cenario_lp([destravada(1, "0.01")], total=3509, v2_maior=False))
        self.assert_caminho_m4(resultado, v2_maior=False)
        avaliacao = resultado["etapas"]["G3"]["brutos"]["lp_v2_sem_avaliacao"]
        self.assertIs(avaliacao["v2_maior_par"], False)
        self.assertEqual(avaliacao["efeito"], gate.ROTULO_LP_V2_SEM_AVALIACAO)
        self.assertIn(TRECHO_LISTA_CURTA, avaliacao["motivo"])
        self.assertTrue(avaliacao["motivo"].endswith("; " + gate.MOTIVO_LP_V2_MENOR))

    def test_tamanho_do_top_n_vem_do_protocolo(self):
        com_um = protocolo_com(lp_holders_top_n=1)
        resultado = self.rodar_com_protocolo(cenario_lp([destravada(1, "0.01")], total=3509), com_um)
        self.assertEqual(self.cobertura(resultado)["tamanho_top_n"], 1)
        self.assertIs(self.cobertura(resultado)["lista_curta"], False)
        self.assert_avaliada(resultado)
        com_onze = protocolo_com(lp_holders_top_n=11)
        resultado = self.rodar_com_protocolo(cenario_lp(lista_tipo_vin(), total=3509), com_onze)
        self.assertIs(self.cobertura(resultado)["lista_curta"], True)
        self.assert_caminho_m4(resultado)

    def test_lista_curta_com_teto_abaixo_traz_as_duas_razoes(self):
        resultado = self.rodar(cenario_lp([destravada(1, "0.000001")], total=3509))
        cobertura = self.cobertura(resultado)
        self.assertIs(cobertura["atinge_minimo"], False)
        self.assertIs(cobertura["lista_curta"], True)
        motivo = self.motivo(resultado)
        self.assertIn(TRECHO_LISTA_CURTA, motivo)
        self.assertIn(TRECHO_TETO_ANTIGO, motivo)
        self.assertLess(motivo.index(TRECHO_LISTA_CURTA), motivo.index(TRECHO_TETO_ANTIGO))

    def test_entrada_destravada_acima_do_limite_continua_vetando_com_lista_curta(self):
        resultado = self.rodar(cenario_lp([destravada(1, "0.6"), queimada("0.395")], total=3))
        self.assertEqual(resultado["veredito"], gate.VEREDITO_VETO)
        self.assertIn(gate.G_LP_DESTRAVADO, resultado["vetos"])
        self.assertIs(self.cobertura(resultado)["lista_curta"], True)
        self.assertIs(self.cobertura(resultado)["avaliado"], False)


class TesteM4fSomaAcimaDeCemMaisTolerancia(CasoGateD):
    def casos(self) -> Dict[str, Tuple[Callable[[str], List[Dict[str, Any]]], Any, str]]:
        return {
            gate.CASO_LP_TOTAL_DESCONHECIDO: (lambda ultima: [queimada("0.6"), travada(1, ultima)], REMOVER, "0.41"),
            gate.CASO_LP_LISTA_COMPLETA: (lambda ultima: [queimada("0.6"), travada(1, ultima)], 2, "0.41"),
            gate.CASO_LP_TOP_N: (dez_entradas_com_a_ultima, 11, "0.11"),
        }

    def test_soma_igual_a_cem_mais_tolerancia_e_aceita_nos_tres_casos(self):
        for caso, (montar, total, ultima) in self.casos().items():
            with self.subTest(caso):
                resultado = self.rodar(cenario_lp(montar(ultima), total=total))
                cobertura = self.cobertura(resultado)
                self.assertEqual(cobertura["caso"], caso)
                self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 101.0, places=9)
                self.assertEqual(cobertura["maximo_pct"], 101.0)
                self.assertIs(cobertura["soma_acima_do_maximo"], False)
                self.assert_avaliada(resultado)

    def test_soma_acima_de_cem_mais_tolerancia_vai_para_o_m4_nos_tres_casos(self):
        acima = {gate.CASO_LP_TOTAL_DESCONHECIDO: "0.4101", gate.CASO_LP_LISTA_COMPLETA: "0.4101", gate.CASO_LP_TOP_N: "0.1101"}
        for caso, (montar, total, _ultima) in self.casos().items():
            for v2_maior in (True, False):
                with self.subTest(caso, v2_maior=v2_maior):
                    resultado = self.rodar(cenario_lp(montar(acima[caso]), total=total, v2_maior=v2_maior))
                    cobertura = self.cobertura(resultado)
                    self.assertEqual(cobertura["caso"], caso)
                    self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 101.01, places=9)
                    self.assertIs(cobertura["soma_acima_do_maximo"], True)
                    self.assertIs(cobertura["atinge_minimo"], True)
                    self.assert_caminho_m4(resultado, v2_maior)
                    self.assertIn(TRECHO_SOMA_ACIMA, self.motivo(resultado))

    def test_soma_acima_no_top_n_nao_zera_mais_o_resultado(self):
        dez_de_quinze = [destravada(indice, "0.15") for indice in range(10)]
        for total in (REMOVER, 10, 50):
            with self.subTest(total=total):
                resultado = self.rodar(cenario_lp(dez_de_quinze, total=total))
                cobertura = self.cobertura(resultado)
                self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 150.0, places=9)
                self.assertIs(cobertura["soma_acima_do_maximo"], True)
                self.assert_caminho_m4(resultado)
        top_n = self.cobertura(self.rodar(cenario_lp(dez_de_quinze, total=50)))
        self.assertEqual(top_n["caso"], gate.CASO_LP_TOP_N)
        self.assertEqual(top_n["maximo_fora_pct"], 0.0)
        self.assertIs(top_n["lista_curta"], False)

    def test_lista_curta_com_soma_acima_traz_as_duas_razoes(self):
        resultado = self.rodar(cenario_lp([queimada("0.55"), travada(1, "0.5")], total=3))
        cobertura = self.cobertura(resultado)
        self.assertEqual(cobertura["caso"], gate.CASO_LP_TOP_N)
        self.assertIs(cobertura["lista_curta"], True)
        self.assertIs(cobertura["soma_acima_do_maximo"], True)
        self.assert_caminho_m4(resultado)
        motivo = self.motivo(resultado)
        self.assertIn(TRECHO_SOMA_ACIMA, motivo)
        self.assertIn(TRECHO_LISTA_CURTA, motivo)
        self.assertNotIn(TRECHO_TETO_ANTIGO, motivo)
        self.assertTrue(motivo.endswith("; " + gate.MOTIVO_LP_V2_MAIOR_PAR))

    def test_maximo_usa_a_tolerancia_do_protocolo(self):
        sem_tolerancia = protocolo_com(lp_lista_tolerancia_pct=0)
        aceita = self.rodar_com_protocolo(cenario_lp([queimada("0.6"), travada(1, "0.4")], total=2), sem_tolerancia)
        self.assertEqual(self.cobertura(aceita)["maximo_pct"], 100.0)
        self.assert_avaliada(aceita)
        acima = self.rodar_com_protocolo(cenario_lp([queimada("0.6"), travada(1, "0.4001")], total=2), sem_tolerancia)
        self.assertIs(self.cobertura(acima)["soma_acima_do_maximo"], True)
        self.assert_caminho_m4(acima)
        tolerancia_maxima = protocolo_com(lp_lista_tolerancia_pct=10)
        self.assert_avaliada(self.rodar_com_protocolo(cenario_lp([queimada("0.6"), travada(1, "0.5")], total=2), tolerancia_maxima))
        self.assert_caminho_m4(self.rodar_com_protocolo(cenario_lp([queimada("0.6"), travada(1, "0.5001")], total=2), tolerancia_maxima))

    def test_percentual_invalido_deixa_os_campos_novos_sem_valor(self):
        resultado = self.rodar(cenario_lp([queimada("0.99"), travada(1, "1.5")], total=2))
        cobertura = self.cobertura(resultado)
        self.assertEqual(cobertura["caso"], gate.CASO_LP_PERCENTUAL_INVALIDO)
        self.assertIsNone(cobertura["soma_acima_do_maximo"])
        self.assertIsNone(cobertura["lista_curta"])
        self.assert_caminho_m4(resultado)
        self.assertNotIn(TRECHO_SOMA_ACIMA, self.motivo(resultado))
        self.assertNotIn(TRECHO_LISTA_CURTA, self.motivo(resultado))

    def test_textos_novos_sem_vocabulario_proibido(self):
        for lista, total in (([destravada(1, "0.01")], 3509), ([queimada("0.55"), travada(1, "0.5")], 3)):
            with self.subTest(total=total):
                self.assert_sem_vocabulario_proibido(self.rodar(cenario_lp(lista, total=total), gate.MODO_INVESTIGAR))
        self.assertEqual(linguagem.ocorrencias_proibidas("\n".join([gate.MOTIVO_LP_SEM_NFT_LISTA_CURTA, gate.MOTIVO_LP_SEM_NFT_SOMA_ACIMA])), [])


class TesteProtocoloDaRodadaD(CasoGateD):
    def assert_recusado(self, protocolo: Dict[str, Any], trecho: str) -> None:
        with self.assertRaises(ValueError) as contexto:
            gate.validar_protocolo_do_gate(protocolo)
        self.assertIn(trecho, str(contexto.exception))
        with self.assertRaises(ValueError):
            gate.contexto_de_membro(Cenario().membro(), gate.MODO_DESCOBRIR, protocolo)
        contexto_gate = Cenario().contexto()
        contexto_gate["limiares"] = dict(protocolo.get("gate") or {})
        with self.assertRaises(ValueError):
            gate.executar_gate(self.cliente_de([]), contexto_gate, {"goplus": 1})
        with self.assertRaises(descobrir.ErroDescoberta) as partida:
            descobrir.conferir_configuracao_da_descoberta(protocolo)
        self.assertEqual(partida.exception.codigo, 2)
        self.assertIn(trecho, str(partida.exception))

    def test_protocolo_atual_traz_os_valores_exatos(self):
        gate.validar_protocolo_do_gate(PROTOCOLO)
        self.assertEqual(PROTOCOLO["gate"]["lp_cobertura_sem_nft"], REGRA_SEM_NFT)
        self.assertEqual(PROTOCOLO["gate"]["nv_reavaliaveis"], REGRA_NV_REAVALIAVEIS)
        self.assertEqual(PROTOCOLO["gate"]["lp_holders_top_n"], 10)
        self.assertIsInstance(PROTOCOLO["gate"]["lp_holders_top_n"], int)
        self.assertEqual(gate.REGRAS_DE_TEXTO_DO_GATE["lp_cobertura_sem_nft"], REGRA_SEM_NFT)
        self.assertEqual(gate.REGRAS_DE_TEXTO_DO_GATE["nv_reavaliaveis"], REGRA_NV_REAVALIAVEIS)
        self.assertEqual(gate.REGRA_LP_SEM_NFT, REGRA_SEM_NFT)
        self.assertIn("lp_holders_top_n", gate.LIMIARES_OBRIGATORIOS)
        self.assertEqual(PROTOCOLO["provisorios"], [])
        resultado = self.rodar(cenario_lp(lista_tipo_vin(), total=3509))
        self.assertEqual(self.cobertura(resultado)["regra_cobertura"], REGRA_SEM_NFT)

    def test_valores_da_rodada_anterior_sao_recusados(self):
        for nome, anterior in VALORES_ANTERIORES.items():
            with self.subTest(nome):
                self.assert_recusado(protocolo_com(**{nome: anterior}), nome)

    def test_top_n_invalido_e_recusado_na_partida(self):
        invalidos = {
            "ausente": REMOVER,
            "nulo": None,
            "verdadeiro": True,
            "falso": False,
            "fracao": 2.5,
            "texto fracionario": "2.5",
            "texto nao numerico": "dez",
            "vazio": "",
            "zero": 0,
            "negativo": -1,
            "infinito": float("inf"),
            "nan": float("nan"),
            "lista": [10],
        }
        for descricao, conteudo in invalidos.items():
            with self.subTest(descricao):
                self.assert_recusado(protocolo_com(lp_holders_top_n=conteudo), "lp_holders_top_n")
        for conteudo in (10, 1, "10", 10.0, 50):
            with self.subTest(conteudo=conteudo):
                gate.validar_protocolo_do_gate(protocolo_com(lp_holders_top_n=conteudo))
                descobrir.conferir_configuracao_da_descoberta(protocolo_com(lp_holders_top_n=conteudo))

    def test_snapshot_recusa_top_n_invalido_antes_da_rede(self):
        for conteudo in (0, True, 2.5, "dez"):
            with self.subTest(conteudo=conteudo):
                protocolo, _sha = protocolo_alterado("gate", "lp_holders_top_n", conteudo)
                with self.assertRaises(snapshot.ErroColeta) as contexto:
                    snapshot.coletar(ClienteProibido(), ASSET_KEY_SNAPSHOT, protocolo=protocolo)
                self.assertEqual(contexto.exception.codigo, 2)
                self.assertIn("lp_holders_top_n", str(contexto.exception))
                self.assertFalse((self.dados / "fichas").exists())

    def test_protocolo_em_disco_tem_a_chave_nova_na_secao_gate(self):
        bruto = json.loads(json.dumps(PROTOCOLO))
        self.assertIn("lp_holders_top_n", bruto["gate"])
        self.assertNotIn("gate.lp_holders_top_n", bruto["provisorios"])


class TesteG3fHostNaoPermitidoNoGate(CasoGateD):
    def test_codigo_novo_existe_e_fica_fora_das_listas_de_rede(self):
        self.assertEqual(gate.NV_HOST_NAO_PERMITIDO, NV_HOST_NAO_PERMITIDO)
        self.assertNotIn(NV_HOST_NAO_PERMITIDO, gate.NV_DE_FALHA_DE_REDE)
        self.assertNotIn(NV_HOST_NAO_PERMITIDO, descobrir.NV_DE_REDE)
        self.assertNotIn(NV_HOST_NAO_PERMITIDO, descobrir.ORIGENS_NV_TRANSITORIO)
        self.assertEqual(linguagem.ocorrencias_proibidas(NV_HOST_NAO_PERMITIDO), [])

    def test_g3_fora_da_allowlist_nao_desconta_o_orcamento(self):
        cenario = Cenario()
        orcamento = {"goplus": 25}
        resultado = self.rodar_com_falhas(cenario, {url_goplus(cenario): recusa_goplus(cenario)}, orcamento=orcamento)
        self.assertEqual(resultado["veredito"], gate.VEREDITO_NAO_VERIFICADO)
        self.assertEqual(resultado["nao_verificado"], [NV_HOST_NAO_PERMITIDO])
        self.assertEqual(resultado["etapas"]["G3"]["nao_verificado"], [NV_HOST_NAO_PERMITIDO])
        self.assertEqual(resultado["nv_transitorios"], {})
        self.assertEqual(orcamento["goplus"], 25)
        brutos = resultado["etapas"]["G3"]["brutos"]
        self.assertEqual(brutos["orcamento_goplus_antes"], 25)
        self.assertEqual(brutos["erro_http"], {"tipo": "HostNaoPermitido", "status": None, "detalhe": None})
        self.assertEqual(brutos["erro"], gate.ERRO_HOST_FORA_DA_ALLOWLIST)
        self.assertNotIn("falha de rede", brutos["erro"])
        self.assertIs(descobrir.nv_reavaliavel(resultado), False)

    def test_g3_com_erro_http_e_host_parado_continua_como_antes(self):
        casos = {
            "erro http": (http_util.ErroHttp(502, "https://api.gopluslabs.io/", "bad gateway"), gate.NV_ERRO_REDE, "ErroHttp"),
            "host parado": (http_util.HostParado("api.gopluslabs.io"), gate.NV_GOPLUS_LIMITE, "HostParado"),
        }
        for nome, (falha_goplus, codigo, tipo) in casos.items():
            with self.subTest(nome):
                cenario = Cenario()
                orcamento = {"goplus": 25}
                resultado = self.rodar_com_falhas(cenario, {url_goplus(cenario): falha_goplus}, orcamento=orcamento)
                self.assertEqual(resultado["nao_verificado"], [codigo])
                self.assertEqual(resultado["etapas"]["G3"]["brutos"]["erro_http"]["tipo"], tipo)
                self.assertEqual(orcamento["goplus"], 24)
                self.assertIs(descobrir.nv_reavaliavel(resultado), True)

    def test_g3_fora_da_allowlist_nao_deriva_nv_sourcify(self):
        cenario = Cenario()
        sourcify_nao_verificado(cenario, "404")
        resultado = self.rodar_com_falhas(cenario, {url_goplus(cenario): recusa_goplus(cenario)})
        self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_SOURCIFY, NV_HOST_NAO_PERMITIDO]))
        self.assertEqual(resultado["nv_transitorios"], {})
        self.assertIs(descobrir.nv_reavaliavel(resultado), False)
        com_erro_http = self.rodar_com_status(cenario, {url_goplus(cenario): 503})
        self.assertEqual(com_erro_http["nv_transitorios"], {gate.NV_SOURCIFY: "goplus_sem_resposta"})

    def test_g4_fora_da_allowlist_da_codigo_proprio_sem_derivado(self):
        cenario = Cenario()
        resultado = self.rodar_com_falhas(cenario, {url_honeypot(cenario): recusa_honeypot(cenario)})
        self.assertEqual(resultado["nao_verificado"], [NV_HOST_NAO_PERMITIDO])
        self.assertEqual(resultado["etapas"]["G4"]["nao_verificado"], [NV_HOST_NAO_PERMITIDO])
        brutos = resultado["etapas"]["G4"]["brutos"]
        self.assertEqual(brutos["erro_http"], {"tipo": "HostNaoPermitido", "status": None, "detalhe": None})
        self.assertEqual(brutos["erro"], gate.ERRO_HOST_FORA_DA_ALLOWLIST)
        self.assertEqual(resultado["nv_transitorios"], {})
        self.assertIs(descobrir.nv_reavaliavel(resultado), False)
        sem_cannot_sell_all = cenario_sem("cannot_sell_all")
        resultado = self.rodar_com_falhas(sem_cannot_sell_all, {url_honeypot(sem_cannot_sell_all): recusa_honeypot(sem_cannot_sell_all)})
        self.assertEqual(sorted(resultado["nao_verificado"]), sorted([NV_HOST_NAO_PERMITIDO, gate.NV_GOPLUS_CAMPOS_NULOS]))
        self.assertEqual(resultado["nv_transitorios"], {})
        self.assertIs(descobrir.nv_reavaliavel(resultado), False)

    def test_g4_com_erro_http_e_host_parado_continua_como_antes(self):
        for status, codigo, tipo in ((500, gate.NV_ERRO_REDE, "ErroHttp"), (429, gate.NV_HOST_PARADO, "HostParado")):
            with self.subTest(status=status):
                cenario = cenario_sem("cannot_sell_all")
                resultado = self.rodar_com_status(cenario, {url_honeypot(cenario): status})
                self.assertEqual(sorted(resultado["nao_verificado"]), sorted([codigo, gate.NV_GOPLUS_CAMPOS_NULOS]))
                self.assertEqual(resultado["etapas"]["G4"]["brutos"]["erro_http"]["tipo"], tipo)
                self.assertEqual(resultado["nv_transitorios"], {gate.NV_GOPLUS_CAMPOS_NULOS: "honeypot_sem_resposta_por_rede"})
                self.assertIs(descobrir.nv_reavaliavel(resultado), True)

    def test_cliente_real_com_allowlist_restrita(self):
        for host, etapa in (("api.gopluslabs.io", "G3"), ("api.honeypot.is", "G4")):
            with self.subTest(host=host):
                cenario = Cenario()
                cliente = ClienteRegistrador(offline=True, fixtures=self.criar_fixtures(cenario.respostas()), hosts_permitidos=http_util.HOSTS_DESCOBERTA - {host})
                orcamento = {"goplus": 25}
                resultado = self.rodar(cenario, cliente=cliente, orcamento=orcamento)
                self.assertEqual(resultado["nao_verificado"], [NV_HOST_NAO_PERMITIDO])
                self.assertEqual(resultado["etapas"][etapa]["brutos"]["erro_http"]["tipo"], "HostNaoPermitido")
                self.assertEqual(resultado["nv_transitorios"], {})
                self.assertEqual(orcamento["goplus"], 25 if etapa == "G3" else 24)
                self.assertNotIn(host, cliente.hosts_usados())
                self.assertIs(descobrir.nv_reavaliavel(resultado), False)

    def test_g3_e_g4_fora_da_allowlist_juntos(self):
        cenario = Cenario()
        sourcify_nao_verificado(cenario, "404")
        resultado = self.rodar_com_falhas(cenario, {url_goplus(cenario): recusa_goplus(cenario), url_honeypot(cenario): recusa_honeypot(cenario)})
        self.assertEqual(sorted(resultado["nao_verificado"]), sorted([gate.NV_SOURCIFY, NV_HOST_NAO_PERMITIDO]))
        self.assertEqual(resultado["nv_transitorios"], {})
        self.assertIs(descobrir.nv_reavaliavel(resultado), False)


class TesteG3fPredicadosDaDescoberta(BaseReavaliacao):
    def test_predicado_de_reavaliacao_recusa_o_codigo_novo(self):
        casos = [
            falha(NV_HOST_NAO_PERMITIDO),
            falha("NV_ERRO_REDE", NV_HOST_NAO_PERMITIDO),
            dict(falha(NV_HOST_NAO_PERMITIDO), nv_transitorios={NV_HOST_NAO_PERMITIDO: "goplus_sem_resposta"}),
            dict(falha(NV_HOST_NAO_PERMITIDO), nv_transitorios={NV_HOST_NAO_PERMITIDO: "sourcify_sem_resposta_por_rede"}),
            dict(falha(descobrir.NV_LIQUIDEZ, NV_HOST_NAO_PERMITIDO), falha_de_rede_token_pairs=True),
        ]
        for resultado in casos:
            with self.subTest(resultado=resultado):
                self.assertIs(descobrir.nv_reavaliavel(resultado), False)
                self.assertNotIn(NV_HOST_NAO_PERMITIDO, descobrir.codigos_de_falha_transitoria(resultado))
        self.assertIs(descobrir.tem_falha_de_rede(falha(NV_HOST_NAO_PERMITIDO)), False)
        self.assertIs(descobrir.reavaliacao_recuperou(falha(NV_HOST_NAO_PERMITIDO)), True)


class TesteG3fNaRunENoVerificarFunil(BaseReavaliacao):
    def run_com_allowlist(self) -> Tuple[CenarioReavaliacao, str, str, str]:
        cenario = CenarioReavaliacao({0: [falha(NV_HOST_NAO_PERMITIDO), APROVADO], 4: [falha("NV_ERRO_REDE"), APROVADO]})
        self.rodar_ok(cenario, "tudo")
        return cenario, self.ultima_run(), cenario.chave(0), cenario.chave(4)

    def verificar_adulterado(self, run_id: str, alterar: Callable[[Dict[str, Any]], None]) -> Tuple[bool, List[str]]:
        original = self.gate_ck(run_id)
        adulterado = json.loads(json.dumps(original))
        alterar(adulterado)
        descobrir.gravar_checkpoint(run_id, "gate.json", adulterado)
        try:
            return verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())
        finally:
            descobrir.gravar_checkpoint(run_id, "gate.json", original)

    def test_run_com_o_codigo_novo_nao_reavalia_e_passa_no_verificar_funil(self):
        cenario, run_id, alfa, epsilon = self.run_com_allowlist()
        gate_ck = self.gate_ck(run_id)
        self.assertEqual(gate_ck["resultados"][alfa]["nao_verificado"], [NV_HOST_NAO_PERMITIDO])
        self.assertNotIn("tentativa_anterior", gate_ck["resultados"][alfa])
        self.assertEqual(gate_ck["reavaliados"], [epsilon])
        self.assertEqual(gate_ck["nao_reavaliados"], {})
        self.assert_chamadas_do_gate(cenario, run_id, {epsilon: 2})
        self.assert_verificacao_ok(run_id)

    def test_verificar_funil_recusa_o_codigo_novo_como_reavaliado(self):
        _cenario, run_id, alfa, epsilon = self.run_com_allowlist()

        def reavaliado_por_allowlist(gate_ck: Dict[str, Any]) -> None:
            anterior = dict(gate_ck["resultados"][alfa])
            novo = dict(gate_ck["resultados"][epsilon])
            novo["asset_key"] = alfa
            novo["tentativa_anterior"] = anterior
            novo["reavaliacao"] = dict(novo["reavaliacao"], motivos_anteriores=[NV_HOST_NAO_PERMITIDO], recuperado=True)
            gate_ck["resultados"][alfa] = novo
            gate_ck["reavaliados"].append(alfa)
            gate_ck["recuperados"].append(alfa)

        def nao_reavaliado_por_allowlist(gate_ck: Dict[str, Any]) -> None:
            gate_ck["nao_reavaliados"][alfa] = descobrir.MOTIVO_SEM_ORCAMENTO_GOPLUS

        def allowlist_com_origem_forjada(gate_ck: Dict[str, Any]) -> None:
            gate_ck["resultados"][alfa]["nv_transitorios"] = {NV_HOST_NAO_PERMITIDO: "goplus_sem_resposta"}
            reavaliado_por_allowlist(gate_ck)

        casos = {
            "reavaliado": (reavaliado_por_allowlist, "cuja tentativa anterior não era NAO_VERIFICADO reavaliável"),
            "nao reavaliado": (nao_reavaliado_por_allowlist, "sem resultado NAO_VERIFICADO reavaliável"),
            "origem forjada": (allowlist_com_origem_forjada, "cuja tentativa anterior não era NAO_VERIFICADO reavaliável"),
        }
        for nome, (alterar, trecho) in casos.items():
            with self.subTest(nome):
                ok, erros = self.verificar_adulterado(run_id, alterar)
                self.assertFalse(ok)
                self.assertTrue(any(trecho in erro and alfa in erro for erro in erros), erros)

        def reavaliado_por_rede(gate_ck: Dict[str, Any]) -> None:
            gate_ck["resultados"][alfa]["nao_verificado"] = ["NV_ERRO_REDE"]
            reavaliado_por_allowlist(gate_ck)
            gate_ck["resultados"][alfa]["reavaliacao"]["motivos_anteriores"] = ["NV_ERRO_REDE"]

        _ok, erros = self.verificar_adulterado(run_id, reavaliado_por_rede)
        self.assertFalse(any("cuja tentativa anterior" in erro and alfa in erro for erro in erros), erros)
        self.assert_verificacao_ok(run_id)


class TesteG3fNaFicha(CasoGateD):
    def dados_com_gate(self, resultado_gate: Dict[str, Any]) -> Dict[str, Any]:
        return {"ficha_id": "ficha-sintetica", "gate": resultado_gate}

    def test_codigo_novo_e_sem_explicacao_possivel(self):
        self.assertIn(NV_HOST_NAO_PERMITIDO, ficha.NV_SEM_EXPLICACAO_POSSIVEL)
        self.assertNotIn(NV_HOST_NAO_PERMITIDO, ficha.NV_EXPLICAVEIS)
        cenario = Cenario()
        resultado = self.rodar_com_falhas(cenario, {url_goplus(cenario): recusa_goplus(cenario)}, gate.MODO_INVESTIGAR)
        self.assertEqual(resultado["nao_verificado"], [NV_HOST_NAO_PERMITIDO])
        self.assertIs(ficha.nv_explicavel(NV_HOST_NAO_PERMITIDO, resultado), False)
        self.assertEqual(ficha.checagens_que_nao_rodaram(resultado), [])
        faltas = ficha.requisitos_tese_faltantes(self.dados_com_gate(resultado))
        self.assertIn("gate NAO_VERIFICADO em item que explicação não resolve: " + NV_HOST_NAO_PERMITIDO, faltas)
        self.assertFalse(any(falta.startswith("checagem não rodou") for falta in faltas), faltas)
        self.assertEqual(linguagem.ocorrencias_proibidas("\n".join(faltas)), [])

    def test_codigo_de_rede_continua_como_checagem_que_nao_rodou(self):
        cenario = Cenario()
        resultado = self.rodar_com_status(cenario, {url_goplus(cenario): 503})
        self.assertEqual(ficha.checagens_que_nao_rodaram(resultado), [gate.NV_ERRO_REDE])
        faltas = ficha.requisitos_tese_faltantes(self.dados_com_gate(resultado))
        self.assertFalse(any(falta.startswith("gate NAO_VERIFICADO em item que explicação não resolve") for falta in faltas), faltas)

    def test_codigo_novo_junto_de_nv_explicavel(self):
        cenario = cenario_sem("cannot_sell_all")
        resultado = self.rodar_com_falhas(cenario, {url_honeypot(cenario): recusa_honeypot(cenario)}, gate.MODO_INVESTIGAR)
        self.assertEqual(sorted(resultado["nao_verificado"]), sorted([NV_HOST_NAO_PERMITIDO, gate.NV_GOPLUS_CAMPOS_NULOS]))
        self.assertEqual(ficha.checagens_que_nao_rodaram(resultado), [])
        faltas = ficha.requisitos_tese_faltantes(self.dados_com_gate(resultado))
        self.assertIn("gate NAO_VERIFICADO em item que explicação não resolve: " + NV_HOST_NAO_PERMITIDO, faltas)

