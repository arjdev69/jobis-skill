from __future__ import annotations

import unittest
from pathlib import Path

from test_descobrir import BaseDescoberta, CenarioFalso, tokens_padrao

import descobrir
import linguagem
import protocolo as protocolo_descoberta

RAIZ_SKILL = Path(__file__).resolve().parent.parent
CONFIRMACAO_NO_D7 = "confirmado pelo investidor no D7 em 09/12/2026"


class TesteValoresConfirmadosNoD7(unittest.TestCase):
    def test_protocolo_sem_provisorios_e_com_os_valores_confirmados(self):
        protocolo, _sha = protocolo_descoberta.carregar()
        self.assertEqual(protocolo["provisorios"], [])
        self.assertEqual(protocolo["gate"]["liq_inflada_fracao_material"], 0.1)
        self.assertEqual(protocolo["gate"]["lp_fungivel_cobertura_min_pct"], 50)
        self.assertEqual(protocolo["versao"], "protocolo_descoberta_v1")
        self.assertEqual(protocolo["estado"], "rascunho")
        self.assertIsNone(protocolo["congelado_em"])

    def test_documentacao_registra_a_confirmacao_dos_dois_valores(self):
        for nome in ("SKILL.md", "references/descoberta.md"):
            with self.subTest(arquivo=nome):
                texto = (RAIZ_SKILL / nome).read_text(encoding="utf-8")
                self.assertEqual(texto.count(CONFIRMACAO_NO_D7), 2)
                self.assertNotIn("**provisório**", texto)
                self.assertNotIn("listado em `provisorios`", texto)

    def test_skill_registra_o_congelamento_com_o_sha_do_protocolo(self):
        skill = (RAIZ_SKILL / "SKILL.md").read_text(encoding="utf-8")
        _protocolo, sha = protocolo_descoberta.carregar()
        self.assertIn(f"foi congelado no D7 em 2026-12-09T11:08:09Z, com sha256 `{sha[:16]}`", skill)
        self.assertNotIn("segue em rascunho", skill)
        self.assertNotIn("não congelar antes de um novo `--medir`", skill)


class TesteCongelarComOProtocoloConfirmado(BaseDescoberta):
    def test_previa_sem_valor_provisorio_e_so_registra_com_confirmo(self):
        cenario = CenarioFalso(tokens_padrao())
        codigo, saida = self.rodar(cenario, "congelar")
        self.assertEqual(codigo, descobrir.CODIGO_DECISAO, saida)
        self.assertNotIn("valor provisório", saida)
        self.assertIn("descobrir.py congelar --confirmo", saida)
        self.assertEqual(self.execucoes(), [])
        self.assertEqual(linguagem.ocorrencias_proibidas(saida), [])
        codigo, saida = self.rodar(cenario, "congelar", "--confirmo")
        self.assertEqual(codigo, descobrir.CODIGO_OK, saida)
        registros = self.execucoes()
        self.assertEqual([registro["tipo"] for registro in registros], ["congelamento"])
        self.assertEqual(registros[0]["protocolo_sha256"], protocolo_descoberta.carregar()[1])
        self.assertEqual(registros[0]["protocolo_versao"], "protocolo_descoberta_v1")


if __name__ == "__main__":
    unittest.main()
