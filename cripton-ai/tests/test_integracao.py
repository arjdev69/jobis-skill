from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from unittest import mock

from apoio import RAIZ_SKILL, CasoComDados, carregar_fixture, resposta_fixture

import cadeia
import cenarios
import comum
import contestar
import desfechos
import descobrir
import ficha
import gate
import http_util
import ledger
import linguagem
import protocolo as protocolo_descoberta
import quarentena
import reconfirmar
import revisar
import snapshot
import validar_ficha
import verificar_funil
from test_decisoes_gate_f import RedeFalsa, SemRedeReal, cliente_com_rede_falsa
from test_descobrir import manifesto_ponta_a_ponta
from test_desfechos import par_dex as par_dex_desfechos
from test_desfechos import url_dex, url_serie
from test_gate import ENDERECO_PAR, ENDERECO_TOKEN, Cenario, par_dex
from test_snapshot import contrato_coingecko, respostas_coleta

FICHA_LIMPA = "20261207T120000Z-ethereum-11111111"
FICHA_REVISAO = "20270308T120000Z-ethereum-11111111"
URL_CAMBIO_AS_OF = "https://api.frankfurter.dev/v1/2026-12-07?base=USD&symbols=BRL"
ARQUIVO_REGRESSAO = RAIZ_SKILL / "tests" / "fixtures" / "regressao" / "esperado.json"
VARIAVEL_ATUALIZAR = "CRIPTON_ATUALIZAR_REGRESSAO"


def executar(modulo: Any, argumentos: Sequence[str]) -> Tuple[int, str, str]:
    saida = io.StringIO()
    erro = io.StringIO()
    with redirect_stdout(saida), redirect_stderr(erro):
        try:
            codigo = modulo.main(list(argumentos))
        except SystemExit as encerramento:
            codigo = encerramento.code if isinstance(encerramento.code, int) else 2
    return codigo, saida.getvalue(), erro.getvalue()


def milissegundos(dia: str) -> int:
    return int(datetime.strptime(dia, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)


def listagem(pasta: Path) -> List[str]:
    if not pasta.exists():
        return []
    return sorted(str(caminho.relative_to(pasta)) for caminho in pasta.rglob("*"))


class CasoIntegracao(CasoComDados):
    def setUp(self) -> None:
        super().setUp()
        self.entradas = Path(tempfile.mkdtemp(prefix="entradas-"))
        self.addCleanup(shutil.rmtree, self.entradas, True)
        self.saidas: List[str] = []
        self.dados_reais_antes = listagem(RAIZ_SKILL / "data")

    def tearDown(self) -> None:
        self.assertEqual(listagem(RAIZ_SKILL / "data"), self.dados_reais_antes, "um teste escreveu na pasta data/ real")
        super().tearDown()

    def rodar(self, modulo: Any, *argumentos: str, esperado: int = 0) -> Tuple[str, str]:
        codigo, saida, erro = executar(modulo, argumentos)
        self.saidas.append(saida + erro)
        self.assertEqual(codigo, esperado, f"{modulo.__name__} {list(argumentos)}\nstdout: {saida}\nstderr: {erro}")
        return saida, erro

    def arquivo(self, nome: str, conteudo: Any) -> str:
        caminho = self.entradas / nome
        if isinstance(conteudo, str):
            caminho.write_text(conteudo, encoding="utf-8")
        else:
            caminho.write_text(json.dumps(conteudo, ensure_ascii=False), encoding="utf-8")
        return str(caminho)

    def usar_fixtures(self, respostas: List[Dict[str, Any]]) -> None:
        pasta = self.criar_fixtures(respostas)
        os.environ["CRIPTON_OFFLINE"] = "1"
        os.environ["CRIPTON_FIXTURES"] = str(pasta)

    def ler_ficha(self, ficha_id: str) -> dict:
        return comum.ler_json(self.dados / "fichas" / ficha_id / "ficha.json")

    def coletar(self, cenario: Cenario, contrato: Optional[dict] = None, origem: str = "amigo") -> str:
        respostas = respostas_coleta(cenario, contrato=contrato)
        respostas.append(resposta_fixture(URL_CAMBIO_AS_OF, carregar_fixture("cenarios", "cambio_dia_util.json")))
        self.usar_fixtures(respostas)
        self.rodar(snapshot, "coletar", f"{cenario.rede}:{cenario.endereco}", "--origem", origem)
        prefixo = comum.para_datetime(comum.agora_utc()).strftime("%Y%m%dT%H%M%SZ")
        return f"{prefixo}-{cenario.rede}-{cenario.endereco[2:10]}"

    def iniciar_ficha(self, cenario: Cenario, contrato: Optional[dict] = None) -> str:
        ficha_id = self.coletar(cenario, contrato)
        self.assertTrue((self.dados / "fichas" / ficha_id / "snapshot.json").exists(), ficha_id)
        self.rodar(cenarios, "calcular", "--ficha", ficha_id)
        self.rodar(ficha, "iniciar", ficha_id, "--modelo", "modelo-integracao")
        return ficha_id

    def assert_saidas_sem_vocabulario_proibido(self) -> None:
        for texto in self.saidas:
            self.assertEqual(linguagem.ocorrencias_proibidas(texto), [], texto)
            self.assertEqual(quarentena.procurar_segredos(texto), [], texto)


class TesteFluxoInvestigar(CasoIntegracao):
    def test_investigar_da_coleta_ao_livro_e_a_revisao(self):
        self.rodar(ficha, "config", "--ordem-usd", "500", "--limite-perda-pct", "50")
        ficha_id = self.iniciar_ficha(Cenario())
        self.assertEqual(ficha_id, FICHA_LIMPA)

        documento = self.ler_ficha(ficha_id)
        self.assertEqual(documento["identidade"]["asset_key"], f"ethereum:{ENDERECO_TOKEN}")
        self.assertTrue(documento["identidade"]["confirmada"])
        self.assertEqual(documento["gate"]["veredito"], gate.VEREDITO_APROVADO)
        self.assertEqual([evidencia["id"] for evidencia in documento["evidencias"]][:2], ["E1", "E2"])
        self.assertEqual(documento["cenarios"]["source_url"], f"arquivo:fichas/{ficha_id}/cenarios.json")
        self.assertEqual(documento["cenarios"]["dados"]["cambio"]["data_pedida"], "2026-12-07")
        self.assertEqual(documento["cenarios"]["dados"]["cambio"]["data_efetiva"], "2026-12-07")
        self.assertTrue(documento["cenarios"]["dados"]["linhas"])
        self.assertIn(gate.ROTULO_PROTOCOLO_SEM_DADO, documento["gate"]["rotulos"])
        self.assertIn(ficha.LACUNA_PROTOCOLO, [lacuna["texto"] for lacuna in documento["lacunas"]])
        self.assertEqual(documento["d5"]["ordem_referencia_usd"]["valor"], 500.0)

        self.rodar(
            ficha,
            "fonte",
            ficha_id,
            "--url",
            "https://docs.exemplo-sintetico.org/tokenomics",
            "--tipo",
            "primaria",
            "--observed-at",
            "2026-12-07T11:50:00Z",
            "--resumo",
            "Documentação descreve recompra com parte das taxas do protocolo.",
        )
        self.rodar(ficha, "tese", ficha_id, self.arquivo("tese_cedo.md", "Tese escrita antes da contratese."), esperado=5)

        self.rodar(contestar, "preparar", ficha_id)
        entrada_contestar = comum.ler_json(self.dados / "fichas" / ficha_id / "contestar_input.json")
        self.assertEqual(quarentena.campos_proibidos_presentes(entrada_contestar), [])
        self.assertNotIn("tese", {chave for chave in entrada_contestar if chave != "tese_ausente"})
        resposta = {
            "objecoes": [
                {"texto": "A liquidez está num único par v3.", "evidence_id": "E1"},
                {"texto": "A recompra depende de taxas que podem cair.", "evidence_id": "E3"},
            ],
            "modelo": "subagente-integracao",
        }
        self.rodar(contestar, "gravar", ficha_id, self.arquivo("contratese.json", resposta))

        self.definir_agora("2026-12-07T12:10:00Z")
        self.rodar(ficha, "tese", ficha_id, self.arquivo("tese.md", "A recompra com taxas pode sustentar a demanda se o volume se mantiver."))
        self.rodar(
            ficha,
            "definir",
            ficha_id,
            "invalidacoes",
            self.arquivo(
                "invalidacoes.json",
                [
                    {"metrica": "liquidez_soma_usd", "operador": "<", "limiar": 100000, "prazo": "2027-06-01"},
                    {"metrica": "volume_24h_usd", "operador": "<", "limiar": 1000, "prazo": "2027-06-01"},
                ],
            ),
        )
        self.rodar(
            ficha,
            "definir",
            ficha_id,
            "rubrica",
            self.arquivo(
                "rubrica.json",
                {
                    "liquidez": {"nivel": "fraco", "motivo": "Um único par concentra a liquidez.", "evidence_id": "E1"},
                    "seguranca": {"nivel": "neutro", "motivo": "Gate aprovado; sinal, não prova.", "evidence_id": "E2"},
                },
            ),
        )
        self.rodar(ficha, "definir", ficha_id, "mecanismo_valor", self.arquivo("mecanismo.json", {"texto": "Recompra com parte das taxas.", "evidence_id": "E3"}))
        self.rodar(ficha, "definir", ficha_id, "riscos", self.arquivo("riscos.json", [{"texto": "A liquidez depende de um único par.", "evidence_id": "E1"}]))
        self.rodar(
            ficha,
            "definir",
            ficha_id,
            "catalisadores",
            self.arquivo("catalisadores.json", [{"texto": "Revisão trimestral das taxas do protocolo.", "data": "2027-02-01", "evidence_id": "E3"}]),
        )

        documento = self.ler_ficha(ficha_id)
        pendentes = sorted(set(documento["gate"].get("requer_explicacao") or []) | set(documento["gate"].get("nao_verificado") or []))
        if pendentes:
            explicacoes = {codigo: "Conferido na documentação citada em E3." for codigo in pendentes}
            self.rodar(ficha, "definir", ficha_id, "explicacoes_gate", self.arquivo("explicacoes.json", explicacoes))

        self.rodar(ficha, "decisao", ficha_id, "--decisao", "acompanhar", "--motivo", "ainda sem status", "--confianca", "baixa", esperado=5)
        self.rodar(ficha, "status", ficha_id, "tese")
        self.rodar(ficha, "render", ficha_id)
        self.rodar(validar_ficha, ficha_id)
        markdown = (self.dados / "fichas" / ficha_id / "ficha.md").read_text(encoding="utf-8")
        for rotulo in ("texto do emissor", "sinal, não prova", "impacto fiscal: não calculado"):
            self.assertIn(rotulo, markdown)

        self.rodar(ledger, "registrar", ficha_id, esperado=4)
        self.rodar(ficha, "decisao", ficha_id, "--decisao", "acompanhar sem posição", "--motivo", "espera ainda não passou", "--confianca", "media", "--p", "0.15", esperado=5)
        self.definir_agora("2026-12-08T13:00:00Z")
        self.rodar(ficha, "decisao", ficha_id, "--decisao", "acompanhar sem posição", "--motivo", "quero ver mais um trimestre", "--confianca", "media", "--p", "0.15")
        self.rodar(validar_ficha, ficha_id)
        self.rodar(ledger, "registrar", ficha_id)
        self.rodar(ledger, "registrar", ficha_id, esperado=5)
        self.rodar(ficha, "definir", ficha_id, "regra_realizacao", self.arquivo("regra.json", "Reavaliar com snapshot novo."), esperado=5)
        self.rodar(ledger, "verify")

        congelada = comum.ler_json(self.dados / "fichas" / ficha_id / "congelada.json")
        self.assertEqual(congelada["status"], "tese")
        self.assertEqual(congelada["p"]["valor"], 0.15)
        entradas = cadeia.ler(self.dados / "ledger.jsonl")
        self.assertEqual([(entrada["tipo"], entrada["id"]) for entrada in entradas], [("tese", ficha_id)])
        data_revisao = congelada["data_revisao"]

        saida, _erro = self.rodar(ledger, "list-due", "--data", "2027-03-08")
        self.assertIn(ficha_id, saida)
        self.assertLessEqual(data_revisao, "2027-03-08")

        self.definir_agora("2027-03-08T12:00:00Z")
        cenario_novo = Cenario()
        cenario_novo.pares_brutos = [par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, liq_cotacao=10.0)]
        novo_id = self.coletar(cenario_novo, origem="revisão")
        self.assertEqual(novo_id, FICHA_REVISAO)
        saida, _erro = self.rodar(revisar, "checar", ficha_id, novo_id, "--json")
        checagem = json.loads(saida)
        estados = {item["metrica"]: item["estado"] for item in checagem["resultados"]}
        self.assertEqual(estados["liquidez_soma_usd"], "disparada")
        self.assertEqual(estados["volume_24h_usd"], "não disparada")
        self.rodar(revisar, "registrar", ficha_id, "--desfecho", "tese invalidada pela liquidez", "--decisao-tomada", "nenhuma", "--snapshot-novo", novo_id)
        self.rodar(ledger, "verify")
        saida, _erro = self.rodar(ledger, "list-due", "--data", "2027-03-08")
        self.assertNotIn(ficha_id, saida)

        (self.dados / "fichas" / ficha_id / "congelada.json").write_text(
            (self.dados / "fichas" / ficha_id / "congelada.json").read_text(encoding="utf-8").replace("0.15", "0.16", 1), encoding="utf-8"
        )
        self.rodar(ledger, "verify", esperado=1)
        self.assert_saidas_sem_vocabulario_proibido()

    def test_token_vetado_so_fecha_como_nao_investigavel_e_entra_no_livro(self):
        self.rodar(ficha, "config", "--ordem-usd", "500", "--limite-perda-pct", "50")
        cenario = Cenario(simbolo="ISCA", nome="Moeda Isca", gecko_id="moeda-isca")
        cenario.goplus = carregar_fixture("gate", "goplus_tipo_honeypot.json")
        cenario.honeypot = carregar_fixture("gate", "honeypot_simulado.json")
        cenario.pares_brutos = [par_dex("ethereum", ENDERECO_TOKEN, ENDERECO_PAR, versao="v2", compras=80, vendas=0, simbolo="ISCA", nome="Moeda Isca")]
        ficha_id = self.iniciar_ficha(cenario)
        documento = self.ler_ficha(ficha_id)
        self.assertEqual(documento["gate"]["veredito"], gate.VEREDITO_VETO)
        self.assertIn(gate.G_HONEYPOT_SIMULADO, documento["gate"]["vetos"])

        self.rodar(ficha, "status", ficha_id, "tese", esperado=1)
        self.rodar(ficha, "status", ficha_id, "sem tese", esperado=1)
        self.rodar(ficha, "status", ficha_id, "não investigável")
        self.rodar(ficha, "render", ficha_id)
        self.rodar(validar_ficha, ficha_id)
        self.rodar(ledger, "registrar", ficha_id)
        self.rodar(ledger, "verify")
        self.assertEqual(comum.ler_json(self.dados / "fichas" / ficha_id / "congelada.json")["status"], "não investigável")
        self.assert_saidas_sem_vocabulario_proibido()


class TesteDescobertaAlimentaDesfechos(CasoIntegracao):
    def test_run_de_coorte_vira_pendencias_e_desfechos_contra_btc(self):
        protocolo = protocolo_descoberta.carregar()[0]
        fixtures = self.criar_fixtures(manifesto_ponta_a_ponta(protocolo))
        saida, erro = io.StringIO(), io.StringIO()
        with redirect_stdout(saida), redirect_stderr(erro):
            codigo = descobrir.main(["tudo"], fabrica_cliente=lambda: http_util.Cliente(offline=True, fixtures=fixtures, hosts_permitidos=http_util.HOSTS_DESCOBERTA))
        self.saidas.append(saida.getvalue() + erro.getvalue())
        self.assertEqual(codigo, 0, saida.getvalue() + erro.getvalue())
        inicios = [registro for registro in cadeia.ler(descobrir.caminho_execucoes()) if registro.get("tipo") == "inicio"]
        self.assertEqual(len(inicios), 1)
        run_id = inicios[0]["run_id"]
        valido, erros = verificar_funil.verificar(run_id)
        self.assertTrue(valido, erros)

        runs = desfechos.runs_de_coorte()
        self.assertEqual([run["run_id"] for run in runs], [run_id])
        self.assertEqual(runs[0]["btc_usd"], 1.5)
        self.assertEqual(runs[0]["data"].isoformat(), "2026-12-07")

        membros = desfechos.membros_da_run(run_id)
        self.assertTrue(membros)
        gecko_por_chave = {membro["asset_key"]: membro["gecko_id"] for membro in membros}
        self.assertEqual(sorted(gecko_por_chave.values()), ["alfa-protocol", "beta-finance"])
        for membro in membros:
            self.assertEqual(membro["preco_usd"], 1.5)

        pendentes = desfechos.pendentes("2027-03-10")
        self.assertEqual(len(pendentes), 3 * len(membros))
        self.assertEqual({item["data_alvo"] for item in pendentes}, {"2027-03-07", "2027-06-07", "2027-12-07"})

        respostas = [resposta_fixture(url_serie("bitcoin", 4), {"prices": [[milissegundos("2027-03-07"), 1.5]]})]
        for chave, gecko_id in gecko_por_chave.items():
            rede, endereco = comum.separar_asset_key(chave)
            chain = comum.REDES[rede]["dexscreener"]
            respostas.append(resposta_fixture(url_serie(gecko_id, 4), {"prices": [[milissegundos("2027-03-07"), 3.0]]}))
            respostas.append(resposta_fixture(url_dex(chain, endereco), [par_dex_desfechos(chain, endereco, 500000.0, 100.0)]))
        pasta = self.criar_fixtures(respostas)
        self.definir_agora("2027-03-10T12:00:00Z")
        self.rodar(desfechos, "coletar", "--offline", "--fixtures", str(pasta))

        linhas = [linha for linha in cadeia.ler(desfechos.caminho_desfechos()) if linha.get("tipo") == "desfecho"]
        self.assertEqual(len(linhas), len(membros))
        for linha in linhas:
            self.assertEqual(linha["run_id"], run_id)
            self.assertEqual(linha["horizonte_meses"], 3)
            self.assertEqual(linha["estado"], "ok", linha)
            self.assertAlmostEqual(linha["retorno_bruto_vs_btc"]["valor"], 1.0, places=9)
            self.assertAlmostEqual(linha["retorno_liquido_vs_btc"]["valor"], 2.0 * 0.98 - 1.0, places=9)
            self.assertFalse(linha["evento"])
        self.assertEqual(len(desfechos.pendentes("2027-03-10")), 2 * len(membros))
        self.assertTrue(cadeia.verificar(desfechos.caminho_desfechos())[0])
        self.assert_saidas_sem_vocabulario_proibido()


CAMPOS_MERCADO_REGRESSAO = (
    "preco_usd",
    "market_cap_usd",
    "fdv_usd",
    "oferta_circulante",
    "oferta_total",
    "oferta_maxima",
    "volume_24h_usd",
    "liquidez_soma_usd",
    "liquidez_maior_par_usd",
    "idade_dias",
    "promocao_paga",
)


def cenarios_regressao() -> Dict[str, Tuple[Cenario, Optional[dict]]]:
    limpo = Cenario()
    sem_dado = Cenario(endereco="0x" + "ab" * 20, simbolo="EVS", nome="Valor Sintetico", gecko_id="valor-sintetico")
    contrato_sem_dado = contrato_coingecko(sem_dado, market_cap={"usd": 0.0}, circulating_supply=0.0, max_supply=None)
    isca = Cenario(endereco="0x" + "cd" * 20, simbolo="ISCA", nome="Moeda Isca", gecko_id="moeda-isca")
    isca.goplus = carregar_fixture("gate", "goplus_tipo_honeypot.json")
    isca.honeypot = carregar_fixture("gate", "honeypot_simulado.json")
    isca.pares_brutos = [par_dex("ethereum", isca.endereco, ENDERECO_PAR, versao="v2", compras=80, vendas=0, simbolo="ISCA", nome="Moeda Isca")]
    arbitrum = Cenario(rede="arbitrum", endereco="0x" + "ef" * 20, simbolo="ARBS", nome="Arbitro Sintetico", gecko_id="arbitro-sintetico")
    heuristica = Cenario(endereco="0x" + "a5" * 20, simbolo="HEUR", nome="Heuristica Sintetica", gecko_id="heuristica-sintetica")
    heuristica.honeypot = carregar_fixture("gate", "honeypot_so_heuristica.json")
    heuristica.pares_brutos = [par_dex("ethereum", heuristica.endereco, ENDERECO_PAR, simbolo="HEUR", nome="Heuristica Sintetica")]
    lp_nft = Cenario(endereco="0x" + "b7" * 20, simbolo="LPNF", nome="Posicao Sintetica", gecko_id="posicao-sintetica")
    lp_nft.goplus["lp_holders"] = carregar_fixture("gate", "goplus_lp_nft_com_poeira_destravada.json")
    lp_nft.pares_brutos = [par_dex("ethereum", lp_nft.endereco, ENDERECO_PAR, versao="v2", simbolo="LPNF", nome="Posicao Sintetica")]
    return {
        "limpo_ethereum": (limpo, None),
        "sem_dado_mcap_e_max_supply": (sem_dado, contrato_sem_dado),
        "honeypot_simulado": (isca, None),
        "arbitrum_sem_honeypot_is": (arbitrum, None),
        "honeypot_so_heuristica_g4b": (heuristica, None),
        "lp_nft_com_poeira_destravada_v2_maior_m4b": (lp_nft, None),
        "lp_nft_queimada_49_e_destravada_1_v2_maior_m4c": (cenario_lp_v2_unico("c4", "LPQT", "Queima Sintetica", "goplus_lp_nft_com_queimada_49_e_destravada_1.json"), None),
        "lp_v2_distribuido_top_10_m4d": (cenario_lp_v2_unico("d6", "LPDS", "Distribuido Sintetico", "goplus_lp_v2_distribuido_top_10.json"), None),
        "lp_v2_poeira_sozinha_v2_maior_m4d": (cenario_lp_v2_unico("e8", "LPPO", "Poeira Sintetica", "goplus_lp_v2_poeira_sozinha.json"), None),
        "lp_v2_metade_queimada_fora_no_limite_m4d": (cenario_lp_v2_unico("f2", "LPMQ", "Metade Sintetica", "goplus_lp_v2_metade_queimada_top_n.json"), None),
        "lp_v2_destravada_sozinha_lista_curta_m4e": (cenario_lp_v2_unico("a8", "LPCU", "Lista Curta Sintetica", "goplus_lp_v2_destravada_sozinha_top_n.json"), None),
        "lp_v2_soma_acima_lista_completa_m4f": (cenario_lp_v2_unico("c1", "LPSC", "Soma Completa Sintetica", "goplus_lp_v2_soma_acima_lista_completa.json"), None),
        "lp_v2_soma_acima_top_n_cheia_m4f": (cenario_lp_v2_unico("d3", "LPST", "Soma Topn Sintetica", "goplus_lp_v2_soma_acima_top_n.json"), None),
        "lp_v2_soma_no_limite_aceita_m4f": (cenario_lp_v2_unico("e5", "LPLM", "Limite Sintetico", "goplus_lp_v2_soma_no_limite_lista_completa.json"), None),
        "lp_nft_soma_fungivel_acima_101_v2_maior_m4g": (cenario_lp_v2_unico("c9", "LPNS", "Soma Nft Sintetica", "goplus_lp_nft_soma_acima_queimada_80_e_travada_70.json"), None),
    }


def cenario_lp_v2_unico(sufixo: str, simbolo: str, nome: str, fixture_lp: str) -> Cenario:
    cenario = Cenario(endereco="0x" + sufixo * 20, simbolo=simbolo, nome=nome, gecko_id=nome.lower().replace(" ", "-"))
    cenario.goplus.update(carregar_fixture("gate", fixture_lp))
    cenario.pares_brutos = [par_dex("ethereum", cenario.endereco, ENDERECO_PAR, versao="v2", simbolo=simbolo, nome=nome)]
    return cenario


def valor_ou_sem_dado(registro: Any) -> Any:
    if not isinstance(registro, dict):
        return registro
    if comum.eh_sem_dado(registro):
        return {"sem_dado": registro.get("motivo")}
    return registro.get("valor")


def hashes_metodologia() -> Dict[str, str]:
    arquivos = [RAIZ_SKILL / "SKILL.md"] + sorted((RAIZ_SKILL / "references").glob("*.md"))
    return {str(caminho.relative_to(RAIZ_SKILL)): comum.sha256_bytes(caminho.read_bytes()) for caminho in arquivos}


class TesteRegressaoDaSkill(CasoIntegracao):
    def resumo(self, ficha_id: str, codigo_validacao: int) -> Dict[str, Any]:
        documento = self.ler_ficha(ficha_id)
        mercado = documento["snapshot"]["mercado"]
        resultado_gate = documento["gate"]
        cenarios_dados = (documento.get("cenarios") or {}).get("dados") or {}
        return {
            "identidade_confirmada": documento["identidade"]["confirmada"],
            "mercado": {campo: valor_ou_sem_dado(mercado.get(campo)) for campo in CAMPOS_MERCADO_REGRESSAO},
            "gate": {
                "veredito": resultado_gate["veredito"],
                **{lista: sorted(ficha.codigos_do_gate(resultado_gate, (lista,))) for lista in ("vetos", "requer_explicacao", "nao_verificado", "rotulos")},
            },
            "pendencias_gate": sorted(ficha.pendencias_gate(documento)),
            "cobertura": documento["cobertura"],
            "lacunas": [lacuna["texto"] for lacuna in documento["lacunas"]],
            "cenarios": {
                "multiplos": [linha.get("multiplo") for linha in cenarios_dados.get("linhas") or []],
                "ocultos": cenarios_dados.get("ocultos"),
                "slippage_impacto_pct": valor_ou_sem_dado((cenarios_dados.get("slippage_entrada") or {}).get("impacto_pct")),
                "usd_brl": valor_ou_sem_dado((cenarios_dados.get("cambio") or {}).get("usd_brl")),
            },
            "codigo_validacao_rascunho": codigo_validacao,
        }

    def test_teste8_fichas_fixas_nao_mudam_em_silencio(self):
        self.rodar(ficha, "config", "--ordem-usd", "500", "--limite-perda-pct", "50")
        ativos = {}
        fichas_por_cenario = {}
        for nome, (cenario, contrato) in cenarios_regressao().items():
            ficha_id = self.iniciar_ficha(cenario, contrato)
            self.rodar(ficha, "render", ficha_id)
            codigo, _saida, _erro = executar(validar_ficha, [ficha_id])
            ativos[nome] = self.resumo(ficha_id, codigo)
            fichas_por_cenario[nome] = ficha_id
        atual = {"versao_metodologia": comum.VERSAO_METODOLOGIA, "metodologia": hashes_metodologia(), "ativos": ativos}
        if os.environ.get(VARIAVEL_ATUALIZAR) == "1":
            ARQUIVO_REGRESSAO.parent.mkdir(parents=True, exist_ok=True)
            ARQUIVO_REGRESSAO.write_text(json.dumps(atual, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        self.assertTrue(ARQUIVO_REGRESSAO.exists(), f"regressão sem referência: rode com {VARIAVEL_ATUALIZAR}=1 uma vez e revise o arquivo")
        esperado = json.loads(ARQUIVO_REGRESSAO.read_text(encoding="utf-8"))
        instrucao = f"se a mudança for intencional, rode com {VARIAVEL_ATUALIZAR}=1 e revise o diff de {ARQUIVO_REGRESSAO.relative_to(RAIZ_SKILL)}"
        self.maxDiff = None
        self.assertEqual(atual["ativos"], esperado["ativos"], "as fichas de regressão mudaram; " + instrucao)
        self.assertEqual(atual["versao_metodologia"], esperado["versao_metodologia"], "versão da metodologia mudou; " + instrucao)
        self.assertEqual(atual["metodologia"], esperado["metodologia"], "SKILL.md ou references/ mudou sem rodar a regressão de novo; " + instrucao)
        self.assertEqual(ativos["limpo_ethereum"]["gate"]["veredito"], gate.VEREDITO_APROVADO)
        self.assertEqual(ativos["honeypot_simulado"]["gate"]["veredito"], gate.VEREDITO_VETO)
        self.assertEqual(ativos["sem_dado_mcap_e_max_supply"]["mercado"]["market_cap_usd"], {"sem_dado": ativos["sem_dado_mcap_e_max_supply"]["mercado"]["market_cap_usd"]["sem_dado"]})
        self.assertIn(gate.ROTULO_SEM_COBERTURA_HONEYPOT, ativos["arbitrum_sem_honeypot_is"]["gate"]["rotulos"])
        heuristica = ativos["honeypot_so_heuristica_g4b"]["gate"]
        self.assertEqual(heuristica["veredito"], gate.VEREDITO_NAO_VERIFICADO)
        self.assertEqual(heuristica["vetos"], [])
        self.assertIn(gate.NV_HONEYPOT_HEURISTICA, heuristica["nao_verificado"])
        lp_nft = ativos["lp_nft_com_poeira_destravada_v2_maior_m4b"]["gate"]
        self.assertEqual(lp_nft["veredito"], gate.VEREDITO_NAO_VERIFICADO)
        self.assertEqual(lp_nft["vetos"], [])
        self.assertIn(gate.NV_GOPLUS_CAMPOS_NULOS, lp_nft["nao_verificado"])
        self.assertNotIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, lp_nft["rotulos"])
        etapas_heuristica = self.ler_ficha(fichas_por_cenario["honeypot_so_heuristica_g4b"])["gate"]["etapas"]
        self.assertEqual(etapas_heuristica["G4"]["brutos"]["honeypot_heuristica"]["efeito"], gate.NV_HONEYPOT_HEURISTICA)
        self.assertIs(etapas_heuristica["G4"]["brutos"]["honeypot_heuristica"]["taxas_no_limite"], True)
        brutos_lp = self.ler_ficha(fichas_por_cenario["lp_nft_com_poeira_destravada_v2_maior_m4b"])["gate"]["etapas"]["G3"]["brutos"]
        self.assertEqual(brutos_lp["campos_nulos"], ["lp_holders"])
        self.assertIs(brutos_lp["lp_v2_cobertura_fungivel"]["atinge_minimo"], False)
        self.assertAlmostEqual(brutos_lp["lp_v2_cobertura_fungivel"]["cobertura_fungivel_pct"], 1.0, places=9)
        self.assertEqual(brutos_lp["lp_v2_cobertura_fungivel"]["efeito"], gate.NV_GOPLUS_CAMPOS_NULOS)
        self.assert_cenarios_m4c_e_m4d(ativos, fichas_por_cenario)
        self.assert_cenarios_m4e_e_m4f(ativos, fichas_por_cenario)
        self.assert_cenario_m4g(ativos, fichas_por_cenario)

    def cobertura_lp(self, ficha_id: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        brutos = self.ler_ficha(ficha_id)["gate"]["etapas"]["G3"]["brutos"]
        return brutos, brutos["lp_v2_cobertura_fungivel"]

    def assert_caminho_m4_com_v2_maior(self, resumo_gate: Dict[str, Any], brutos: Dict[str, Any], cobertura: Dict[str, Any]) -> None:
        self.assertEqual(resumo_gate["veredito"], gate.VEREDITO_NAO_VERIFICADO)
        self.assertEqual(resumo_gate["vetos"], [])
        self.assertIn(gate.NV_GOPLUS_CAMPOS_NULOS, resumo_gate["nao_verificado"])
        self.assertNotIn(gate.ROTULO_LP_V2_SEM_AVALIACAO, resumo_gate["rotulos"])
        self.assertEqual(brutos["campos_nulos"], ["lp_holders"])
        self.assertIs(cobertura["avaliado"], False)
        self.assertEqual(cobertura["efeito"], gate.NV_GOPLUS_CAMPOS_NULOS)
        self.assertIs(brutos["lp_v2_sem_avaliacao"]["v2_maior_par"], True)

    def assert_cenarios_m4c_e_m4d(self, ativos: Dict[str, Any], fichas_por_cenario: Dict[str, str]) -> None:
        brutos, cobertura = self.cobertura_lp(fichas_por_cenario["lp_nft_queimada_49_e_destravada_1_v2_maior_m4c"])
        self.assert_caminho_m4_com_v2_maior(ativos["lp_nft_queimada_49_e_destravada_1_v2_maior_m4c"]["gate"], brutos, cobertura)
        self.assertEqual(cobertura["contagem"], gate.CONTAGEM_SO_QUEIMADAS_OU_TRAVADAS)
        self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 50.0, places=9)
        self.assertAlmostEqual(cobertura["cobertura_usada_pct"], 49.0, places=9)
        self.assertIs(cobertura["atinge_minimo"], False)
        distribuido = ativos["lp_v2_distribuido_top_10_m4d"]["gate"]
        self.assertEqual(distribuido["veredito"], gate.VEREDITO_APROVADO, distribuido)
        self.assertEqual(distribuido["nao_verificado"], [])
        brutos, cobertura = self.cobertura_lp(fichas_por_cenario["lp_v2_distribuido_top_10_m4d"])
        self.assertEqual((cobertura["caso"], cobertura["total_lp_holders"], cobertura["n_fungiveis"]), (gate.CASO_LP_TOP_N, 1200, 10))
        self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 8.0, places=9)
        self.assertAlmostEqual(cobertura["maximo_fora_pct"], 0.5, places=9)
        self.assertIs(cobertura["avaliado"], True)
        self.assertEqual(cobertura["efeito"], gate.EFEITO_LP_AVALIADO_PELOS_FUNGIVEIS)
        self.assertNotIn("lp_v2_sem_avaliacao", brutos)
        brutos, cobertura = self.cobertura_lp(fichas_por_cenario["lp_v2_poeira_sozinha_v2_maior_m4d"])
        self.assert_caminho_m4_com_v2_maior(ativos["lp_v2_poeira_sozinha_v2_maior_m4d"]["gate"], brutos, cobertura)
        self.assertEqual((cobertura["caso"], cobertura["total_lp_holders"]), (gate.CASO_LP_TOP_N, 2))
        self.assertLess(cobertura["teto_pct"], 100.0 - cobertura["tolerancia_pct"])
        self.assertIs(cobertura["atinge_minimo"], False)
        self.assertIs(cobertura["lista_curta"], True)
        brutos, cobertura = self.cobertura_lp(fichas_por_cenario["lp_v2_metade_queimada_fora_no_limite_m4d"])
        self.assert_caminho_m4_com_v2_maior(ativos["lp_v2_metade_queimada_fora_no_limite_m4d"]["gate"], brutos, cobertura)
        self.assertEqual((cobertura["caso"], cobertura["total_lp_holders"]), (gate.CASO_LP_TOP_N, 3))
        self.assertIs(cobertura["atinge_minimo"], True)
        self.assertAlmostEqual(cobertura["maximo_fora_pct"], cobertura["limite_destravado_pct"], places=9)
        self.assertIs(cobertura["maximo_fora_atinge_limite_destravado"], True)
        self.assertIs(cobertura["lista_curta"], True)

    def assert_cenarios_m4e_e_m4f(self, ativos: Dict[str, Any], fichas_por_cenario: Dict[str, str]) -> None:
        brutos, cobertura = self.cobertura_lp(fichas_por_cenario["lp_v2_destravada_sozinha_lista_curta_m4e"])
        self.assert_caminho_m4_com_v2_maior(ativos["lp_v2_destravada_sozinha_lista_curta_m4e"]["gate"], brutos, cobertura)
        self.assertEqual((cobertura["caso"], cobertura["n_fungiveis"], cobertura["total_lp_holders"], cobertura["tamanho_top_n"]), (gate.CASO_LP_TOP_N, 1, 3509, 10))
        self.assertGreaterEqual(cobertura["teto_pct"], 100.0 - cobertura["tolerancia_pct"])
        self.assertIs(cobertura["maximo_fora_atinge_limite_destravado"], False)
        self.assertIs(cobertura["lista_curta"], True)
        self.assertIs(cobertura["soma_acima_do_maximo"], False)
        for nome, caso in (("lp_v2_soma_acima_lista_completa_m4f", gate.CASO_LP_LISTA_COMPLETA), ("lp_v2_soma_acima_top_n_cheia_m4f", gate.CASO_LP_TOP_N)):
            brutos, cobertura = self.cobertura_lp(fichas_por_cenario[nome])
            self.assert_caminho_m4_com_v2_maior(ativos[nome]["gate"], brutos, cobertura)
            self.assertEqual(cobertura["caso"], caso, nome)
            self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 105.0, places=9)
            self.assertIs(cobertura["soma_acima_do_maximo"], True)
            self.assertIs(cobertura["atinge_minimo"], True)
            self.assertIs(cobertura["lista_curta"], False if caso == gate.CASO_LP_TOP_N else None)
        self.assertEqual(cobertura["maximo_fora_pct"], 0.0)
        no_limite = ativos["lp_v2_soma_no_limite_aceita_m4f"]["gate"]
        self.assertEqual(no_limite["veredito"], gate.VEREDITO_APROVADO, no_limite)
        self.assertEqual(no_limite["nao_verificado"], [])
        brutos, cobertura = self.cobertura_lp(fichas_por_cenario["lp_v2_soma_no_limite_aceita_m4f"])
        self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 101.0, places=9)
        self.assertEqual((cobertura["caso"], cobertura["soma_acima_do_maximo"], cobertura["avaliado"]), (gate.CASO_LP_LISTA_COMPLETA, False, True))
        self.assertNotIn("lp_v2_sem_avaliacao", brutos)

    def assert_cenario_m4g(self, ativos: Dict[str, Any], fichas_por_cenario: Dict[str, str]) -> None:
        nome = "lp_nft_soma_fungivel_acima_101_v2_maior_m4g"
        brutos, cobertura = self.cobertura_lp(fichas_por_cenario[nome])
        self.assert_caminho_m4_com_v2_maior(ativos[nome]["gate"], brutos, cobertura)
        self.assertEqual((cobertura["regra_cobertura"], cobertura["contagem"]), (gate.REGRA_LP_COM_NFT, gate.CONTAGEM_SO_QUEIMADAS_OU_TRAVADAS))
        self.assertAlmostEqual(cobertura["cobertura_fungivel_pct"], 150.0, places=9)
        self.assertAlmostEqual(cobertura["cobertura_usada_pct"], 150.0, places=9)
        self.assertEqual((cobertura["maximo_pct"], cobertura["atinge_minimo"], cobertura["soma_acima_do_maximo"]), (101.0, True, True))


TRECHO_TOP_N_ATE_O_MAXIMO = "No `top_n`, S de 100 a 101 continua zerando o máximo fora da lista"
TRECHO_TOP_N_NO_PASSADO = "ela ainda zerava o máximo fora da lista"
TRECHO_CASOS_SEM_TOP_N_COM_M4F = "avaliada se S chegar a 99 sem passar de 101 (M4f)"
TRECHO_TOP_N_COM_M4E_E_M4F = "avaliada se a lista estiver cheia (M4e), S não passar de 101 (M4f)"
TRECHO_M4D_COM_M4E_E_M4F = "A lista só é avaliada se passar nessa conta, não for curta (M4e) e não somar mais de 101 (M4f)"
TRECHOS_M4D_COMO_CONDICAO_SUFICIENTE = ("avaliada se a soma chegar a 99", "Total maior: avaliada se")


def lista_lp_sem_nft(percentuais: Sequence[float]) -> List[Dict[str, Any]]:
    return [{"percentual": percentual} for percentual in percentuais]


class TesteDocumentacaoDaM4dComM4eEM4f(unittest.TestCase):
    def setUp(self) -> None:
        self.limiares = gate._limiares(protocolo_descoberta.carregar()[0])

    def cobertura(self, percentuais: Sequence[float], total: Optional[int]) -> Dict[str, Any]:
        return gate._cobertura_sem_nft(lista_lp_sem_nft(percentuais), self.limiares, total)

    def linhas_da_m4d_na_referencia(self) -> List[str]:
        texto = (RAIZ_SKILL / "references" / "descoberta.md").read_text(encoding="utf-8")
        linhas = texto.splitlines()
        inicio = next(indice for indice, linha in enumerate(linhas) if linha.startswith("  - Sem posição NFT (M4d, M4e e M4f"))
        return linhas[inicio : inicio + 5]

    def test_top_n_cheio_com_soma_ate_101_zera_o_maximo_fora_e_a_referencia_diz_isso_no_presente(self):
        ate_o_maximo = self.cobertura([10.0] * 9 + [10.5], 50)
        self.assertEqual(
            (ate_o_maximo["caso"], ate_o_maximo["lista_curta"], ate_o_maximo["maximo_fora_pct"], ate_o_maximo["soma_acima_do_maximo"], ate_o_maximo["avaliado"]),
            (gate.CASO_LP_TOP_N, False, 0.0, False, True),
        )
        acima_do_maximo = self.cobertura([10.0] * 9 + [11.5], 50)
        self.assertEqual(
            (acima_do_maximo["caso"], acima_do_maximo["maximo_fora_pct"], acima_do_maximo["soma_acima_do_maximo"], acima_do_maximo["avaliado"]),
            (gate.CASO_LP_TOP_N, 0.0, True, False),
        )
        linhas = self.linhas_da_m4d_na_referencia()
        bloco = "\n".join(linhas)
        self.assertIn(TRECHO_TOP_N_ATE_O_MAXIMO, bloco)
        self.assertNotIn(TRECHO_TOP_N_NO_PASSADO, bloco)
        self.assertIn(TRECHO_CASOS_SEM_TOP_N_COM_M4F, linhas[1])
        self.assertIn(TRECHO_TOP_N_COM_M4E_E_M4F, linhas[2])
        self.assertEqual(linguagem.ocorrencias_proibidas(bloco), [])

    def test_m4d_da_skill_nao_apresenta_a_conta_como_suficiente_sem_m4e_e_m4f(self):
        completa_acima = self.cobertura([10.5] * 10, 10)
        self.assertEqual(
            (completa_acima["caso"], completa_acima["atinge_minimo"], completa_acima["soma_acima_do_maximo"], completa_acima["avaliado"]),
            (gate.CASO_LP_LISTA_COMPLETA, True, True, False),
        )
        curta = self.cobertura([1.0], 3509)
        self.assertEqual(
            (curta["caso"], curta["atinge_minimo"], curta["maximo_fora_atinge_limite_destravado"], curta["lista_curta"], curta["avaliado"]),
            (gate.CASO_LP_TOP_N, True, False, True, False),
        )
        texto = (RAIZ_SKILL / "SKILL.md").read_text(encoding="utf-8")
        linha_m4d = next(linha for linha in texto.splitlines() if linha.startswith("- **M4d**"))
        self.assertIn(TRECHO_M4D_COM_M4E_E_M4F, linha_m4d)
        for trecho in TRECHOS_M4D_COMO_CONDICAO_SUFICIENTE:
            self.assertNotIn(trecho, linha_m4d)
        self.assertEqual(linguagem.ocorrencias_proibidas(linha_m4d), [])


HOST_DESVIO_COM_TLD_REAL = "redirecionado.example.com"
DESTINO_DESVIO_COM_TLD_REAL = f"https://{HOST_DESVIO_COM_TLD_REAL}/caminho?token=valor-sintetico"
DESTINO_DESVIO_NA_ALLOWLIST = "https://api.honeypot.is/v2/desvio-sintetico"
TIPO_DESVIO_FORA_DA_ALLOWLIST = "RedirecionamentoForaDaAllowlist"
MARCADOR_LINK_REMOVIDO = "link removido"
MENSAGEM_RPC_INDISPONIVEL = "identidade não confirmada: RPC público indisponível; rode de novo"
TRECHO_RPC_INDISPONIVEL_NA_SKILL = "RPC público indisponível; rode de novo"
INICIO_G3H_NA_SKILL = "- **G3h**"
INICIO_G3H_NA_REFERENCIA = "- Redirecionamento para host fora da allowlist do comando (G3h)"
INICIO_COLETAR_NA_FICHA = "2. `snapshot.py coletar <asset_key>"
TRECHO_G0_SO_NO_DESCOBRIR = "as RPCs todas desviadas para fora dão `NV_HOST_NAO_PERMITIDO` no `descobrir`"
TRECHO_RPCS_NO_INVESTIGAR_NA_REFERENCIA = "No `investigar`, esse caso das RPCs não chega ao G0"
TRECHO_RPCS_NO_INVESTIGAR_NA_SKILL = "No `investigar`, RPCs todas desviadas para fora não chegam ao G0"
TRECHO_RPCS_NO_INVESTIGAR_NA_FICHA = "inclusive com todas as RPCs redirecionadas para host fora da allowlist do comando (G3h)"
TRECHO_FORA_DO_GATE_SEM_MUDANCA = "Fora do gate, os códigos de saída, os vereditos e os estados de run não mudam"
TEXTO_ANTIGO_FORA_DO_GATE = "Fora do gate, segue o caminho de `ErroHttp`, com os mesmos códigos de saída."
TRECHO_HOST_DESTINO_NO_SNAPSHOT = "fica inteiro em `erro_http.host_destino` do G3 ou do G4 no `snapshot.json`"


def linha_que_comeca_com(caminho: Path, inicio: str) -> str:
    linhas = [linha for linha in caminho.read_text(encoding="utf-8").splitlines() if linha.startswith(inicio)]
    if len(linhas) != 1:
        raise AssertionError(f"{caminho.name}: {len(linhas)} linhas começam com {inicio!r}")
    return linhas[0]


class TesteDocumentacaoDaG3hForaDoGate(SemRedeReal, CasoIntegracao):
    def coletar_com_desvios(self, cenario: Cenario, desvios: Dict[str, Tuple[int, str]], esperado: int = 0) -> Tuple[RedeFalsa, str]:
        respostas = respostas_coleta(cenario)
        respostas.append(resposta_fixture(URL_CAMBIO_AS_OF, carregar_fixture("cenarios", "cambio_dia_util.json")))
        self.usar_fixtures(respostas)
        rede = RedeFalsa(respostas, desvios, {})

        def criar_cliente(_argumentos: Any) -> snapshot.ClienteRegistrado:
            cliente = snapshot.ClienteRegistrado(hosts_permitidos=http_util.HOSTS_DESCOBERTA, usar_cache=False, dormir=lambda _segundos: None)
            cliente._opener.add_handler(rede)
            return cliente

        with mock.patch.object(snapshot, "_criar_cliente", criar_cliente):
            saida, erro = self.rodar(snapshot, "coletar", f"{cenario.rede}:{cenario.endereco}", "--origem", "amigo", esperado=esperado)
        self.assertEqual(rede.inesperados, [])
        self.assertFalse(any(HOST_DESVIO_COM_TLD_REAL in pedido for pedido in rede.pedidos), rede.pedidos)
        return rede, saida + erro

    def test_rpcs_todas_desviadas_param_o_investigar_antes_do_gate_e_a_documentacao_diz_isso(self):
        cenario = Cenario()
        rpcs = comum.REDES[cenario.rede]["rpcs"]
        for status in (302, 307):
            with self.subTest(status=status):
                rede, saida = self.coletar_com_desvios(cenario, {url: (status, DESTINO_DESVIO_COM_TLD_REAL) for url in rpcs}, esperado=snapshot.CODIGO_PARCIAL)
                self.assertIn(MENSAGEM_RPC_INDISPONIVEL, saida)
                self.assertNotIn("allowlist", saida)
                self.assertTrue(rede.pedidos)
                self.assertTrue(set(rede.pedidos) <= set(rpcs), rede.pedidos)
                self.assertEqual(listagem(self.dados / "fichas"), [])
        referencia = linha_que_comeca_com(RAIZ_SKILL / "references" / "descoberta.md", INICIO_G3H_NA_REFERENCIA)
        self.assertIn(TRECHO_G0_SO_NO_DESCOBRIR, referencia)
        self.assertIn(TRECHO_RPCS_NO_INVESTIGAR_NA_REFERENCIA, referencia)
        self.assertIn(MENSAGEM_RPC_INDISPONIVEL, referencia)
        linha_skill = linha_que_comeca_com(RAIZ_SKILL / "SKILL.md", INICIO_G3H_NA_SKILL)
        self.assertIn(TRECHO_RPCS_NO_INVESTIGAR_NA_SKILL, linha_skill)
        self.assertIn(TRECHO_RPC_INDISPONIVEL_NA_SKILL, linha_skill)
        passo_coletar = linha_que_comeca_com(RAIZ_SKILL / "references" / "ficha.md", INICIO_COLETAR_NA_FICHA)
        self.assertIn(TRECHO_RPCS_NO_INVESTIGAR_NA_FICHA, passo_coletar)
        for texto in (referencia, linha_skill, passo_coletar):
            self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])

    def test_fora_do_gate_a_skill_diz_que_so_mudam_o_nome_do_tipo_e_o_motivo_da_reconfirmacao(self):
        cenario = Cenario()
        membro = {"asset_key": f"{cenario.rede}:{cenario.endereco}", "definicao_pares": reconfirmar.DEFINICAO_TODOS_OS_PARES}
        url = reconfirmar.URL_TOKEN_PAIRS.format(chain=comum.REDES[cenario.rede]["dexscreener"], endereco=cenario.endereco)
        resultados = {}
        for nome, destino in (("na_allowlist", DESTINO_DESVIO_NA_ALLOWLIST), ("fora", DESTINO_DESVIO_COM_TLD_REAL)):
            cliente, rede = cliente_com_rede_falsa([], {url: (302, destino)}, {}, http_util.HOSTS_DESCOBERTA)
            resultados[nome] = reconfirmar._reconfirmar_um(cliente, membro, 50.0, -50.0, 3.0)
            self.assertEqual(rede.pedidos, [url])
            self.assertEqual(rede.inesperados, [])
        self.assertEqual(resultados["na_allowlist"]["status"], reconfirmar.STATUS_NAO_VERIFICADO)
        self.assertEqual(resultados["fora"]["status"], resultados["na_allowlist"]["status"])
        self.assertEqual(resultados["na_allowlist"]["motivo"], "erro HTTP 302")
        motivo_do_desvio = resultados["fora"]["motivo"]
        self.assertEqual(motivo_do_desvio, "host fora da allowlist")
        linha_skill = linha_que_comeca_com(RAIZ_SKILL / "SKILL.md", INICIO_G3H_NA_SKILL)
        self.assertIn(TRECHO_FORA_DO_GATE_SEM_MUDANCA, linha_skill)
        self.assertIn(f"`{motivo_do_desvio}`", linha_skill)
        self.assertIn(TIPO_DESVIO_FORA_DA_ALLOWLIST, linha_skill)
        self.assertNotIn(TEXTO_ANTIGO_FORA_DO_GATE, linha_skill)
        referencia = linha_que_comeca_com(RAIZ_SKILL / "references" / "descoberta.md", INICIO_G3H_NA_REFERENCIA)
        self.assertIn(f"`{motivo_do_desvio}`", referencia)
        self.assertEqual(linguagem.ocorrencias_proibidas(linha_skill), [])

    def test_host_de_destino_com_tld_real_fica_no_snapshot_e_vira_link_removido_na_copia_da_ficha(self):
        self.rodar(ficha, "config", "--ordem-usd", "500", "--limite-perda-pct", "50")
        cenario = Cenario()
        url_goplus = gate.url_goplus(cenario.rede, cenario.endereco)
        rede, _saida = self.coletar_com_desvios(cenario, {url_goplus: (302, DESTINO_DESVIO_COM_TLD_REAL)})
        self.assertEqual(rede.pedidos.count(url_goplus), 1)
        prefixo = comum.para_datetime(comum.agora_utc()).strftime("%Y%m%dT%H%M%SZ")
        ficha_id = f"{prefixo}-{cenario.rede}-{cenario.endereco[2:10]}"
        gravado = comum.ler_json(self.dados / "fichas" / ficha_id / "snapshot.json")["gate"]
        self.assertEqual(gravado["nao_verificado"], [gate.NV_HOST_NAO_PERMITIDO])
        detalhe_gravado = http_util.DETALHE_REDIRECIONAMENTO_FORA_DA_ALLOWLIST.format(host=HOST_DESVIO_COM_TLD_REAL)
        self.assertEqual(
            gravado["etapas"]["G3"]["brutos"]["erro_http"],
            {"tipo": TIPO_DESVIO_FORA_DA_ALLOWLIST, "status": 302, "detalhe": detalhe_gravado, "host_destino": HOST_DESVIO_COM_TLD_REAL},
        )
        self.rodar(ficha, "iniciar", ficha_id, "--modelo", "modelo-integracao")
        documento = self.ler_ficha(ficha_id)
        self.assertEqual(ficha.pendencias_gate(documento), [gate.NV_HOST_NAO_PERMITIDO])
        self.assertEqual(
            documento["gate"]["etapas"]["G3"]["brutos"]["erro_http"],
            {
                "tipo": TIPO_DESVIO_FORA_DA_ALLOWLIST,
                "status": 302,
                "detalhe": http_util.DETALHE_REDIRECIONAMENTO_FORA_DA_ALLOWLIST.format(host=MARCADOR_LINK_REMOVIDO),
                "host_destino": MARCADOR_LINK_REMOVIDO,
            },
        )
        self.assertNotIn(HOST_DESVIO_COM_TLD_REAL, json.dumps(documento["gate"], ensure_ascii=False))
        referencia = (RAIZ_SKILL / "references" / "ficha.md").read_text(encoding="utf-8")
        itens = [linha for linha in referencia.splitlines() if gate.NV_HOST_NAO_PERMITIDO in linha and TRECHO_HOST_DESTINO_NO_SNAPSHOT in linha]
        self.assertEqual(len(itens), 1)
        self.assertIn(f"`{HOST_DESVIO_COM_TLD_REAL}`", itens[0])
        self.assertIn(f"`{MARCADOR_LINK_REMOVIDO}`", itens[0])
        self.assertEqual(linguagem.ocorrencias_proibidas(itens[0]), [])
        self.assert_saidas_sem_vocabulario_proibido()


if __name__ == "__main__":
    unittest.main()
