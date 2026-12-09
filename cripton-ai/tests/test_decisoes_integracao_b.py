from __future__ import annotations

import unittest
from typing import Any, Dict, List, Optional

from test_decisoes_desfechos_b import CHAVE_INTERVALO, BaseIntervaloDeMorte, secao_de_desfechos
from test_desfechos import CHAVE_C, RUN_ID, SHA_PROTOCOLO_ATUAL

import agendamento
import cadeia
import desfechos
import linguagem
import verificar_funil

IDENTIFICACAO = "desfechos.jsonl: seq 1"
AUSENTE = object()
TRECHO_SEM_HORA = "sem observed_at no formato AAAA-MM-DDTHH:MM:SSZ"
TRECHO_COPIA_SEM_INTERVALO = f"não tem desfechos.{CHAVE_INTERVALO} válido"


def leitura_de_morte(observed_at: Any) -> Dict[str, Any]:
    return {"observed_at": observed_at, "dia_utc": str(observed_at)[:10], "motivo": "sem pares no DEX"}


def linha_morta(*observacoes: Any) -> Dict[str, Any]:
    return {
        "tipo": "desfecho",
        "seq": 1,
        "run_id": RUN_ID,
        "asset_key": CHAVE_C,
        "horizonte_meses": 3,
        "estado": "morto",
        "protocolo_sha256": SHA_PROTOCOLO_ATUAL,
        "leituras_morte": [leitura_de_morte(observacao) for observacao in observacoes],
    }


def inicio_com(secao: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    inicio: Dict[str, Any] = {"tipo": "inicio", "run_id": RUN_ID, "protocolo_sha256": SHA_PROTOCOLO_ATUAL}
    if secao is not None:
        inicio["parametros_desfechos"] = {"desfechos": secao}
    return inicio


def secao_com_intervalo(valor: Any) -> Dict[str, Any]:
    secao = secao_de_desfechos()
    if valor is AUSENTE:
        del secao[CHAVE_INTERVALO]
    else:
        secao[CHAVE_INTERVALO] = valor
    return secao


class TesteVerificarFunilConfereIntervaloDeMorte(unittest.TestCase):
    def erros(self, linha: Dict[str, Any], secao: Optional[Dict[str, Any]]) -> List[str]:
        return verificar_funil.verificar_linha_morta(IDENTIFICACAO, linha, inicio_com(secao))

    def test_leituras_com_exatamente_o_intervalo_passam(self):
        self.assertEqual(self.erros(linha_morta("2026-11-30T20:00:00Z", "2026-12-01T08:00:00Z"), secao_de_desfechos()), [])

    def test_leituras_a_menos_do_intervalo_em_dias_diferentes_sao_acusadas(self):
        erros = self.erros(linha_morta("2026-11-30T23:59:00Z", "2026-12-01T00:01:00Z"), secao_de_desfechos())
        self.assertEqual(len(erros), 1, erros)
        self.assertIn("1 par(es) de leituras consecutivas a menos de 12 h", erros[0])
        self.assertIn(f"desfechos.{CHAVE_INTERVALO}", erros[0])
        self.assertTrue(erros[0].startswith(IDENTIFICACAO), erros)

    def test_um_segundo_a_menos_do_intervalo_e_acusado(self):
        erros = self.erros(linha_morta("2026-11-30T20:00:00Z", "2026-12-01T07:59:59Z"), secao_de_desfechos())
        self.assertEqual(len(erros), 1, erros)

    def test_intervalo_e_medido_em_ordem_de_observed_at(self):
        linha = linha_morta("2026-11-30T20:00:00Z", "2026-12-02T09:00:00Z", "2026-12-01T08:00:00Z")
        self.assertEqual(self.erros(linha, secao_de_desfechos()), [])
        curta = linha_morta("2026-12-02T00:30:00Z", "2026-11-30T23:00:00Z", "2026-12-01T13:00:00Z")
        erros = self.erros(curta, secao_de_desfechos())
        self.assertEqual(len(erros), 1, erros)
        self.assertIn("1 par(es)", erros[0])

    def test_intervalo_da_copia_vale_mesmo_diferente_do_protocolo(self):
        erros = self.erros(linha_morta("2026-11-30T08:00:00Z", "2026-12-01T12:00:00Z"), secao_com_intervalo(30))
        self.assertEqual(len(erros), 1, erros)
        self.assertIn("a menos de 30 h", erros[0])
        self.assertEqual(self.erros(linha_morta("2026-11-30T08:00:00Z", "2026-12-01T14:00:00Z"), secao_com_intervalo(30)), [])

    def test_observed_at_sem_hora_completa_e_acusado(self):
        for valor in ("2026-11-30", "2026-11-30T20:00:00+00:00", "2026-11-30T20:00Z", "ontem", None, 5):
            with self.subTest(observed_at=valor):
                erros = self.erros(linha_morta(valor, "2026-12-01T08:00:00Z"), secao_de_desfechos())
                self.assertTrue(any(TRECHO_SEM_HORA in erro for erro in erros), erros)

    def test_copia_sem_intervalo_valido_e_acusada(self):
        for valor in (AUSENTE, None, 0, -12, "12", True, float("nan"), float("inf"), [12]):
            with self.subTest(valor=valor):
                erros = self.erros(linha_morta("2026-11-30T20:00:00Z", "2026-12-01T08:00:00Z"), secao_com_intervalo(valor))
                self.assertEqual(len(erros), 1, erros)
                self.assertIn(TRECHO_COPIA_SEM_INTERVALO, erros[0])
                self.assertIn("desfechos.py recusa essa cópia", erros[0])

    def test_intervalo_fracionario_aceito(self):
        self.assertEqual(self.erros(linha_morta("2026-11-30T20:00:00Z", "2026-12-01T08:30:00Z"), secao_com_intervalo(12.5)), [])
        self.assertEqual(len(self.erros(linha_morta("2026-11-30T20:00:00Z", "2026-12-01T08:29:00Z"), secao_com_intervalo(12.5))), 1)

    def test_run_sem_copia_nao_confere_o_intervalo_como_a_contagem_minima(self):
        self.assertEqual(self.erros(linha_morta("2026-11-30T23:59:00Z", "2026-12-01T00:01:00Z"), None), [])
        erros = self.erros(linha_morta("2026-11-30", "2026-12-01T00:01:00Z"), None)
        self.assertTrue(any(TRECHO_SEM_HORA in erro for erro in erros), erros)

    def test_mensagens_sem_vocabulario_proibido(self):
        erros = self.erros(linha_morta("2026-11-30", "2026-11-30T23:59:00Z", "2026-12-01T00:01:00Z"), secao_de_desfechos())
        erros += self.erros(linha_morta("2026-11-30T20:00:00Z"), secao_com_intervalo(AUSENTE))
        self.assertGreaterEqual(len(erros), 3, erros)
        for erro in erros:
            self.assertEqual(linguagem.ocorrencias_proibidas(erro), [], erro)


class TesteVerificarFunilComLinhaGravadaPeloDesfechos(BaseIntervaloDeMorte):
    def confirmar_morte(self) -> Dict[str, Any]:
        self.gravar_run_com_copia(secao_de_desfechos())
        self.ler_em("2026-11-30T20:00:00Z")
        self.ler_em("2026-12-01T07:59:00Z")
        resumo = self.ler_em("2026-12-01T08:00:00Z")
        self.assertEqual(resumo["morto"], 1, resumo)
        return self.linha_c()

    def test_linha_morta_do_desfechos_passa_na_verificacao(self):
        self.confirmar_morte()
        registros = cadeia.ler(desfechos.caminho_execucoes())
        self.assertEqual(verificar_funil.verificar_desfechos(registros, self.linhas_desfechos(), RUN_ID), [])

    def test_linha_morta_com_leituras_proximas_e_acusada(self):
        linha = dict(self.confirmar_morte())
        linha["leituras_morte"] = [leitura_de_morte("2026-11-30T20:00:00Z"), leitura_de_morte("2026-12-01T07:59:00Z")]
        registros = cadeia.ler(desfechos.caminho_execucoes())
        erros = verificar_funil.verificar_desfechos(registros, [linha], RUN_ID)
        self.assertTrue(any("a menos de 12 h" in erro for erro in erros), erros)


class TesteAvisoDoAgendamento(unittest.TestCase):
    def test_aviso_diario_cita_o_intervalo_minimo(self):
        texto = agendamento.aviso_desfechos_diario()
        self.assertIn(f"desfechos.{CHAVE_INTERVALO}", texto)
        self.assertIn("R2b", texto)
        self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])


if __name__ == "__main__":
    unittest.main()
