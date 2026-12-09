from __future__ import annotations

import copy
import json
import unittest
from typing import Any, Dict, List, Optional, Tuple
from unittest import mock

from apoio import RAIZ_SKILL, carregar_fixture, resposta_fixture
from test_decisoes_gate_f import DESTINO_FORA, HOST_FORA, RedeFalsa, SemRedeReal
from test_documentacao_g3h_fechamento import INICIO_G3H_NA_REFERENCIA, linha_que_comeca_com
from test_gate import Cenario
from test_integracao import URL_CAMBIO_AS_OF, CasoIntegracao, executar
from test_snapshot import respostas_coleta

import cenarios
import comum
import descobrir
import ficha
import gate
import http_util
import ledger
import linguagem
import snapshot
import validar_ficha

HOST_GOPLUS = "api.gopluslabs.io"
LOCATION_MALFORMADO = "https://[" + HOST_FORA + "/caminho?token=valor-sintetico"
DESTINO_EM_OUTRO_HOST_DA_ALLOWLIST = "https://api.honeypot.is/v2/destino-sintetico"
DETALHE_DO_DESTINO_INVALIDO = "redirecionamento com destino inválido"
PREFIXOS_ANTERIORES_A_F6 = (("horizonte_meses",), ("cobertura",), ("gate", "chamadas"), ("invalidacoes", "[]", "limiar"))
STATUS_HTTP_DO_G3 = "gate.etapas.G3.brutos.erro_http.status"
ORCAMENTO_DO_G3 = "gate.etapas.G3.brutos.orcamento_goplus_antes"
STATUS_HTTP_DO_G4 = "gate.etapas.G4.brutos.erro_http.status"
EXPLICACAO_DO_HOST_NAO_PERMITIDO = "O GoPlus redirecionou a consulta para um host fora da allowlist do comando; a checagem não rodou nesta coleta."
NAO_INVESTIGAVEL = "não investigável"
SEM_TESE = "sem tese"
ID_DO_CONTROLE_DO_302 = "20261207T120500Z-ethereum-"
INICIO_VALORES_RASTREAVEIS = "Números que não são dado observado ficam fora dessa regra"
INICIO_ITEM_A = "- (a) todo número tem `source_url` e `observed_at`"
INICIO_G3J_NA_REFERENCIA = "- Redirecionamento com Location que o `urllib` não consegue interpretar (G3j)"
INICIO_G3J_NA_SKILL = "- **G3j**"
INICIO_FICHA_E_LIVRO_NA_SKILL = "Ficha e livro: **F1** a **F5**"
TRECHO_G3K = "A mensagem não cita a allowlist, e rodar de novo dá o mesmo resultado enquanto o desvio durar."
TRECHOS_DOS_METADADOS_NA_FICHA = (
    "`gate.etapas.G3.brutos.orcamento_goplus_antes`",
    "`gate.etapas.G3.brutos.code_do_cache_descartado`",
    "`erro_http.status` nos brutos do G3, do G4 e do G5 (`gate.etapas.<etapa>.brutos.erro_http.status`)",
    "em cada item de `gate.etapas.G0.brutos.erro_rpc`, `erro_http.status` e `codigo`",
    "valem só no caminho exato, nunca como prefixo",
)
DADOS_DO_ATIVO_COM_A_FONTE_DE_ORIGEM = (
    "`gate.etapas.G0.brutos.decimais_coingecko` é valor rastreável",
    "`gate.etapas.G5.brutos.is_open_source_goplus` é valor rastreável",
    "`gate.etapas.G1.brutos.n_pares` fica `sem_dado`",
)


def campo_do_metadado(caminho: Tuple[str, ...]) -> str:
    inicio = caminho.index("[]") + 1 if "[]" in caminho else caminho.index("brutos") + 1
    return "`" + ".".join(caminho[inicio:]) + "`"

def caminho_exato(texto: str) -> Tuple[str, ...]:
    return tuple(texto.split("."))


class CasoIntegracaoG(SemRedeReal, CasoIntegracao):
    def setUp(self) -> None:
        super().setUp()
        self.rodar(ficha, "config", "--ordem-usd", "500", "--limite-perda-pct", "50")
        self.cenario = Cenario()
        self.respostas = respostas_coleta(self.cenario)
        self.respostas.append(resposta_fixture(URL_CAMBIO_AS_OF, carregar_fixture("cenarios", "cambio_dia_util.json")))
        self.usar_fixtures(self.respostas)
        self.url_goplus = gate.url_goplus(self.cenario.rede, self.cenario.endereco)
        self.url_honeypot = gate.url_honeypot(self.cenario.rede, self.cenario.endereco)

    def coletar_na_rede_falsa(
        self,
        desvios: Optional[Dict[str, Tuple[int, str]]] = None,
        status_por_url: Optional[Dict[str, int]] = None,
        hosts_recusados: frozenset = frozenset(),
        ficha_id: Optional[str] = None,
    ) -> Tuple[str, RedeFalsa]:
        rede = RedeFalsa(self.respostas, desvios or {}, status_por_url or {})
        permitidos = http_util.HOSTS_DESCOBERTA - hosts_recusados

        def criar(_argumentos: Any) -> snapshot.ClienteRegistrado:
            cliente = snapshot.ClienteRegistrado(hosts_permitidos=permitidos, usar_cache=False, dormir=lambda _segundos: None)
            cliente._opener.add_handler(rede)
            return cliente

        argumentos = ["coletar", f"{self.cenario.rede}:{self.cenario.endereco}", "--origem", "amigo"]
        if ficha_id is not None:
            argumentos += ["--ficha-id", ficha_id]
        with mock.patch.object(snapshot, "_criar_cliente", criar):
            self.rodar(snapshot, *argumentos)
        self.assertEqual(rede.inesperados, [])
        self.assertFalse(any(HOST_FORA in pedido for pedido in rede.pedidos), rede.pedidos)
        if ficha_id is None:
            prefixo = comum.para_datetime(comum.agora_utc()).strftime("%Y%m%dT%H%M%SZ")
            ficha_id = f"{prefixo}-{self.cenario.rede}-{self.cenario.endereco[2:10]}"
        self.rodar(cenarios, "calcular", "--ficha", ficha_id)
        self.rodar(ficha, "iniciar", ficha_id, "--modelo", "modelo-integracao")
        return ficha_id, rede

    def ler_snapshot(self, ficha_id: str) -> Dict[str, Any]:
        return comum.ler_json(self.dados / "fichas" / ficha_id / "snapshot.json")

    def numeros_sem_proveniencia_pela_regra_anterior(self, ficha_id: str) -> List[str]:
        with mock.patch.object(validar_ficha, "PROVENIENCIA_DISPENSADA", PREFIXOS_ANTERIORES_A_F6):
            falhas = validar_ficha.checar_numeros(self.ler_ficha(ficha_id))
        prefixo = "(a) número sem source_url e observed_at em "
        self.assertTrue(all(falha.startswith(prefixo) for falha in falhas), falhas)
        return sorted(falha[len(prefixo) :] for falha in falhas)

    def assert_so_metadados_de_falha_sem_proveniencia(self, ficha_id: str, esperados: List[str]) -> None:
        sem_proveniencia = self.numeros_sem_proveniencia_pela_regra_anterior(ficha_id)
        self.assertEqual(sem_proveniencia, sorted(esperados))
        for caminho in sem_proveniencia:
            self.assertIn(caminho_exato(caminho), validar_ficha.METADADOS_DE_FALHA_DO_GATE, caminho)
        self.assertEqual(validar_ficha.checar_numeros(self.ler_ficha(ficha_id)), [])

    def pedir_status(self, ficha_id: str, pedido: str, codigo_esperado: int, final: str) -> Dict[str, Any]:
        codigo, saida, erro = executar(ficha, ["status", ficha_id, pedido])
        self.saidas.append(saida + erro)
        self.assertEqual(codigo, codigo_esperado, saida + erro)
        dados = self.ler_ficha(ficha_id)
        self.assertEqual(dados["status"], final)
        return dados

    def validar_e_registrar(self, ficha_id: str, status: str) -> None:
        self.rodar(ficha, "render", ficha_id)
        self.rodar(validar_ficha, ficha_id)
        self.rodar(ledger, "registrar", ficha_id)
        self.rodar(ledger, "verify")
        congelada = comum.ler_json(self.dados / "fichas" / ficha_id / "congelada.json")
        self.assertEqual(congelada["status"], status)
        self.assertEqual(congelada, self.ler_ficha(ficha_id))
        linhas = (self.dados / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual([(json.loads(linha).get("id"), json.loads(linha).get("status")) for linha in linhas], [(ficha_id, status)])
        self.assert_saidas_sem_vocabulario_proibido()

    def etapa(self, ficha_id: str, nome: str) -> Dict[str, Any]:
        return self.ler_ficha(ficha_id)["gate"]["etapas"][nome]

    def assert_etapa_sem_resposta(self, registro: Dict[str, Any], nao_verificado: List[str], erro_http: Dict[str, Any]) -> None:
        self.assertIsNone(registro["observed_at"])
        self.assertEqual(registro["nao_verificado"], nao_verificado)
        for chave, esperado in erro_http.items():
            self.assertEqual(registro["brutos"]["erro_http"][chave], esperado, chave)


class TesteGoPlusSemRespostaDaColetaAoLivro(CasoIntegracaoG):
    def test_redirecionado_para_fora_da_allowlist_com_explicacao_fecha_sem_tese(self):
        ficha_id, rede = self.coletar_na_rede_falsa(desvios={self.url_goplus: (302, DESTINO_FORA)})
        self.assertEqual(rede.pedidos.count(self.url_goplus), 1)
        g3 = self.etapa(ficha_id, "G3")
        self.assert_etapa_sem_resposta(g3, [gate.NV_HOST_NAO_PERMITIDO], {"tipo": "RedirecionamentoForaDaAllowlist", "status": 302})
        self.assertEqual(g3["brutos"]["orcamento_goplus_antes"], 1)
        self.assertEqual(self.ler_ficha(ficha_id)["gate"]["chamadas"]["goplus"], 1)
        self.assert_so_metadados_de_falha_sem_proveniencia(ficha_id, [STATUS_HTTP_DO_G3, ORCAMENTO_DO_G3])
        explicacao = self.arquivo("explicacao.json", {gate.NV_HOST_NAO_PERMITIDO: EXPLICACAO_DO_HOST_NAO_PERMITIDO})
        self.rodar(ficha, "definir", ficha_id, "explicacoes_gate", explicacao)
        self.pedir_status(ficha_id, "tese", ficha.CODIGO_VALIDACAO, "rascunho")
        self.assertIn(ficha.ORIENTACAO_NV_HOST_NAO_PERMITIDO, self.saidas[-1])
        self.pedir_status(ficha_id, SEM_TESE, ficha.CODIGO_OK, SEM_TESE)
        self.validar_e_registrar(ficha_id, SEM_TESE)

    def test_recusa_direta_pela_allowlist_sem_explicacao_fica_nao_investigavel(self):
        ficha_id, rede = self.coletar_na_rede_falsa(hosts_recusados=frozenset({HOST_GOPLUS}))
        self.assertNotIn(self.url_goplus, rede.pedidos)
        g3 = self.etapa(ficha_id, "G3")
        self.assert_etapa_sem_resposta(g3, [gate.NV_HOST_NAO_PERMITIDO], {"tipo": "HostNaoPermitido", "status": None})
        self.assertEqual(g3["brutos"]["orcamento_goplus_antes"], 1)
        self.assertEqual(self.ler_ficha(ficha_id)["gate"]["chamadas"]["goplus"], 0)
        self.assert_so_metadados_de_falha_sem_proveniencia(ficha_id, [ORCAMENTO_DO_G3])
        dados = self.pedir_status(ficha_id, SEM_TESE, ficha.CODIGO_VALIDACAO, NAO_INVESTIGAVEL)
        self.assertIn(ficha.ORIENTACAO_NV_HOST_NAO_PERMITIDO, dados["status_motivo"])
        self.validar_e_registrar(ficha_id, NAO_INVESTIGAVEL)

    def test_503_fecha_nao_investigavel(self):
        ficha_id, rede = self.coletar_na_rede_falsa(status_por_url={self.url_goplus: 503})
        self.assertEqual(rede.pedidos.count(self.url_goplus), 1)
        g3 = self.etapa(ficha_id, "G3")
        self.assert_etapa_sem_resposta(g3, [gate.NV_ERRO_REDE], {"tipo": "ErroHttp", "status": 503})
        self.assertEqual(g3["brutos"]["orcamento_goplus_antes"], 1)
        self.assertEqual(self.ler_ficha(ficha_id)["gate"]["chamadas"]["goplus"], 1)
        self.assert_so_metadados_de_falha_sem_proveniencia(ficha_id, [STATUS_HTTP_DO_G3, ORCAMENTO_DO_G3])
        self.pedir_status(ficha_id, NAO_INVESTIGAVEL, ficha.CODIGO_OK, NAO_INVESTIGAVEL)
        self.validar_e_registrar(ficha_id, NAO_INVESTIGAVEL)

    def test_location_malformado_vira_erro_rede_contado_e_entra_no_livro(self):
        ficha_id, rede = self.coletar_na_rede_falsa(desvios={self.url_goplus: (302, LOCATION_MALFORMADO)})
        self.assertEqual(rede.pedidos.count(self.url_goplus), 1)
        g3 = self.etapa(ficha_id, "G3")
        self.assert_etapa_sem_resposta(g3, [gate.NV_ERRO_REDE], {"tipo": "ErroHttp", "status": 302, "detalhe": DETALHE_DO_DESTINO_INVALIDO})
        self.assertEqual(g3["brutos"]["orcamento_goplus_antes"], 1)
        resultado_gate = self.ler_snapshot(ficha_id)["gate"]
        self.assertEqual(resultado_gate["chamadas"]["goplus"], 1)
        self.assertEqual(resultado_gate["nv_transitorios"], {})
        self.assertTrue(descobrir.nv_reavaliavel(resultado_gate))
        self.assert_so_metadados_de_falha_sem_proveniencia(ficha_id, [STATUS_HTTP_DO_G3, ORCAMENTO_DO_G3])
        dados = self.pedir_status(ficha_id, SEM_TESE, ficha.CODIGO_VALIDACAO, NAO_INVESTIGAVEL)
        self.assertIn(gate.NV_ERRO_REDE, dados["status_motivo"])
        self.validar_e_registrar(ficha_id, NAO_INVESTIGAVEL)
        pasta = self.dados / "fichas" / ficha_id
        for nome in ("snapshot.json", "ficha.json", "ficha.md", "congelada.json"):
            self.assertNotIn(HOST_FORA, (pasta / nome).read_text(encoding="utf-8"), nome)

    def test_location_malformado_grava_o_mesmo_que_o_302_para_outro_host_da_allowlist_salvo_o_detalhe(self):
        ficha_malformado, _rede = self.coletar_na_rede_falsa(desvios={self.url_goplus: (302, LOCATION_MALFORMADO)})
        ficha_controle, _rede_controle = self.coletar_na_rede_falsa(
            desvios={self.url_goplus: (302, DESTINO_EM_OUTRO_HOST_DA_ALLOWLIST)},
            ficha_id=ID_DO_CONTROLE_DO_302 + self.cenario.endereco[2:10],
        )
        malformado = copy.deepcopy(self.ler_snapshot(ficha_malformado)["gate"])
        controle = copy.deepcopy(self.ler_snapshot(ficha_controle)["gate"])
        self.assertEqual(malformado["etapas"]["G3"]["brutos"]["erro_http"].pop("detalhe"), DETALHE_DO_DESTINO_INVALIDO)
        self.assertIsNone(controle["etapas"]["G3"]["brutos"]["erro_http"].pop("detalhe"))
        g1_malformado = malformado["etapas"]["G1"]
        g1_controle = controle["etapas"]["G1"]
        self.assertEqual(g1_malformado.pop("brutos")["n_pares"], g1_controle.pop("brutos")["n_pares"])
        self.assertEqual(malformado, controle)


class TesteHoneypotSemRespostaDaColetaAoLivro(CasoIntegracaoG):
    def test_503_grava_numero_operacional_e_entra_no_livro(self):
        ficha_id, rede = self.coletar_na_rede_falsa(status_por_url={self.url_honeypot: 503})
        self.assertEqual(rede.pedidos.count(self.url_honeypot), 1)
        self.assert_etapa_sem_resposta(self.etapa(ficha_id, "G4"), [gate.NV_ERRO_REDE], {"tipo": "ErroHttp", "status": 503})
        self.assertIsNotNone(self.etapa(ficha_id, "G3")["observed_at"])
        self.assert_so_metadados_de_falha_sem_proveniencia(ficha_id, [STATUS_HTTP_DO_G4])
        self.pedir_status(ficha_id, NAO_INVESTIGAVEL, ficha.CODIGO_OK, NAO_INVESTIGAVEL)
        self.validar_e_registrar(ficha_id, NAO_INVESTIGAVEL)


class TesteControleSemFalha(CasoIntegracaoG):
    def test_sem_falha_nada_muda_e_entra_no_livro(self):
        ficha_id, _rede = self.coletar_na_rede_falsa()
        dados = self.ler_ficha(ficha_id)
        for nome in ("G0", "G3", "G4", "G5"):
            self.assertIsNotNone(dados["gate"]["etapas"][nome]["observed_at"], nome)
            self.assertNotIn("erro_http", dados["gate"]["etapas"][nome]["brutos"], nome)
        self.assertEqual(self.numeros_sem_proveniencia_pela_regra_anterior(ficha_id), [])
        self.pedir_status(ficha_id, SEM_TESE, ficha.CODIGO_OK, SEM_TESE)
        self.rodar(ficha, "render", ficha_id)
        dados = self.ler_ficha(ficha_id)
        markdown = (self.dados / "fichas" / ficha_id / "ficha.md").read_text(encoding="utf-8")
        depois = validar_ficha.validar_conteudo(dados, markdown)
        with mock.patch.object(validar_ficha, "PROVENIENCIA_DISPENSADA", PREFIXOS_ANTERIORES_A_F6):
            antes = validar_ficha.validar_conteudo(dados, markdown)
        self.assertEqual((depois, antes), ([], []))
        self.validar_e_registrar(ficha_id, SEM_TESE)


class TesteDocumentacaoDaF6EDaG3j(unittest.TestCase):
    def test_a_ficha_e_a_skill_listam_os_metadados_de_falha_do_codigo(self):
        valores = linha_que_comeca_com(RAIZ_SKILL / "references" / "ficha.md", INICIO_VALORES_RASTREAVEIS)
        item_a = linha_que_comeca_com(RAIZ_SKILL / "references" / "ficha.md", INICIO_ITEM_A)
        skill = linha_que_comeca_com(RAIZ_SKILL / "SKILL.md", INICIO_FICHA_E_LIVRO_NA_SKILL)
        for trecho in TRECHOS_DOS_METADADOS_NA_FICHA + DADOS_DO_ATIVO_COM_A_FONTE_DE_ORIGEM:
            self.assertIn(trecho, valores)
        for caminho in validar_ficha.METADADOS_DE_FALHA_DO_GATE:
            self.assertIn(campo_do_metadado(caminho)[1:], valores, caminho)
            self.assertIn(campo_do_metadado(caminho), skill, caminho)
        self.assertIn("nunca como prefixo", item_a)
        self.assertIn("**F6**", skill)
        for texto in (valores, item_a, skill):
            self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])

    def test_a_referencia_e_a_skill_descrevem_a_g3j_e_a_g3k_continua_exata(self):
        referencia = linha_que_comeca_com(RAIZ_SKILL / "references" / "descoberta.md", INICIO_G3J_NA_REFERENCIA)
        skill = linha_que_comeca_com(RAIZ_SKILL / "SKILL.md", INICIO_G3J_NA_SKILL)
        g3h = linha_que_comeca_com(RAIZ_SKILL / "references" / "descoberta.md", INICIO_G3H_NA_REFERENCIA)
        for texto in (referencia, skill):
            self.assertIn(f"`{http_util.DETALHE_REDIRECIONAMENTO_COM_DESTINO_INVALIDO}`", texto)
            self.assertIn(f"`{gate.NV_ERRO_REDE}` reavaliável", texto)
            self.assertIn("`chamadas` e `erros`", texto)
            self.assertIn("1 chamada descontada do orçamento GoPlus", texto)
            self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])
        self.assertIn("vira `ErroHttp`, não uma subclasse", referencia)
        self.assertIn("no 3.9 o 308 não é seguido e continua `ErroHttp` 308", referencia)
        self.assertIn(TRECHO_G3K, g3h)
        self.assertIn("também vira `ErroHttp` 30x desde a G3j", g3h)
        self.assertEqual(linguagem.ocorrencias_proibidas(g3h), [])


if __name__ == "__main__":
    unittest.main()
