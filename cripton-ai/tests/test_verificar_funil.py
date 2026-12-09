from __future__ import annotations

import contextlib
import gzip
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from test_descobrir import BaseDescoberta, CenarioFalso, sinal_rank_correto, tokens_padrao

import cadeia
import comum
import descobrir
import protocolo as protocolo_descoberta
import verificar_funil


def trocar_um_byte_da_chave(linha: str) -> str:
    marcador = '"asset_key":"'
    posicao = linha.index(marcador) + len(marcador)
    novo = "f" if linha[posicao] != "f" else "e"
    return linha[:posicao] + novo + linha[posicao + 1 :]


class BaseVerificacao(BaseDescoberta):
    def run_completa(self, cenario: CenarioFalso = None, caminho_protocolo: Optional[Path] = None) -> str:
        cenario = cenario or CenarioFalso(tokens_padrao())
        codigo, saida = self.rodar(cenario, "tudo", caminho_protocolo=caminho_protocolo)
        self.assertEqual(codigo, 0, saida)
        return self.ultima_run()

    def cli(self, *argv: str):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = verificar_funil.main(list(argv))
        return codigo, saida.getvalue()

    def reescrever_linha(self, caminho: Path, indice: int, troca) -> None:
        linhas = caminho.read_text(encoding="utf-8").splitlines(keepends=True)
        alterada = troca(linhas[indice])
        self.assertNotEqual(alterada, linhas[indice])
        linhas[indice] = alterada
        caminho.write_text("".join(linhas), encoding="utf-8")

    def remover_linha(self, caminho: Path, indice: int) -> None:
        linhas = caminho.read_text(encoding="utf-8").splitlines(keepends=True)
        del linhas[indice]
        caminho.write_text("".join(linhas), encoding="utf-8")

    def inicio_fabricado(self, sha: str, instante: str, **extra: Any) -> Dict[str, Any]:
        run_id = f"{descobrir.carimbo_utc(instante)}-{sha[:8]}"
        registro = {
            "tipo": "inicio",
            "run_id": run_id,
            "as_of_utc": instante,
            "protocolo_versao": "protocolo_descoberta_v1",
            "protocolo_sha256": sha,
            "protocolo_estado": "rascunho",
            "protocolo_congelado": False,
            "seed": comum.sha256_texto(run_id + sha),
            "flags": {"medir": False, "forcar": False, "sem_llm": False, "offline": True},
            "coorte": False,
            "coortes_faltantes": [],
            "contador_runs": 9,
            "contador_forcar": 0,
            "versao_metodologia": comum.VERSAO_METODOLOGIA,
        }
        registro.update(extra)
        return registro


class TesteRunIntegra(BaseVerificacao):
    def test_run_integra_passa_e_cli_ok(self):
        run_id = self.run_completa()
        ok, erros = verificar_funil.verificar()
        self.assertTrue(ok, erros)
        ok, erros = verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())
        self.assertTrue(ok, erros)
        codigo, saida = self.cli("--run-id", run_id)
        self.assertEqual(codigo, 0)
        self.assertIn("ok", saida)
        codigo, saida = self.cli("--json")
        self.assertEqual(codigo, 0)
        self.assertEqual(json.loads(saida), {"ok": True, "erros": []})

    def test_run_em_andamento_verifica_o_que_existe(self):
        cenario = CenarioFalso(tokens_padrao())
        for estagio in ("coletar", "universo", "sinal"):
            self.assertEqual(self.rodar(cenario, estagio)[0], 0)
        ok, erros = verificar_funil.verificar(self.ultima_run(), sinal_rank_modulo=sinal_rank_correto())
        self.assertTrue(ok, erros)

    def test_run_inexistente_e_run_id_invalido(self):
        self.run_completa()
        ok, erros = verificar_funil.verificar("20991231T000000Z-00000000")
        self.assertFalse(ok)
        self.assertTrue(any("inicio ausente" in erro for erro in erros))
        self.assertEqual(self.cli("--run-id", "../fora")[0], 2)


class TesteF16Adulteracao(BaseVerificacao):
    def test_alterar_um_byte_de_execucoes_falha(self):
        run_id = self.run_completa()
        self.reescrever_linha(descobrir.caminho_execucoes(), 1, lambda linha: linha.replace('"lidas":10', '"lidas":11'))
        ok, erros = verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())
        self.assertFalse(ok)
        self.assertTrue(any(erro.startswith("execucoes.jsonl") for erro in erros), erros)
        self.assertEqual(self.cli()[0], 1)

    def test_remover_linha_de_execucoes_falha(self):
        run_id = self.run_completa()
        self.remover_linha(descobrir.caminho_execucoes(), 2)
        ok, erros = verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())
        self.assertFalse(ok)
        self.assertTrue(any(erro.startswith("execucoes.jsonl") for erro in erros), erros)

    def test_alterar_um_byte_de_candidatos_falha(self):
        run_id = self.run_completa()
        self.reescrever_linha(descobrir.caminho_candidatos(), -1, trocar_um_byte_da_chave)
        ok, erros = verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())
        self.assertFalse(ok)
        self.assertTrue(any(erro.startswith("candidatos.jsonl") for erro in erros), erros)

    def test_remover_ultima_linha_de_candidatos_falha(self):
        run_id = self.run_completa()
        self.remover_linha(descobrir.caminho_candidatos(), -1)
        ok, erros = verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())
        self.assertFalse(ok)
        self.assertTrue(any("cabeca" in erro for erro in erros), erros)

    def test_linha_de_desfecho_com_protocolo_diferente_da_coorte_falha(self):
        run_id = self.run_completa()
        inicio = next(registro for registro in self.execucoes() if registro.get("tipo") == "inicio" and registro.get("run_id") == run_id)
        caminho = comum.caminho_dados("descoberta", "desfechos.jsonl")
        cadeia.acrescentar(caminho, {"tipo": "desfecho", "run_id": run_id, "asset_key": "ethereum:0x" + "ab" * 20, "protocolo_sha256": inicio["protocolo_sha256"]})
        ok, erros = verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())
        self.assertTrue(ok, erros)
        for sha in ("0" * 64, None):
            cadeia.acrescentar(caminho, {"tipo": "desfecho", "run_id": run_id, "asset_key": "ethereum:0x" + "cd" * 20, "protocolo_sha256": sha})
        cadeia.acrescentar(caminho, {"tipo": "desfecho", "run_id": "20991231T000000Z-00000000", "protocolo_sha256": inicio["protocolo_sha256"]})
        ok, erros = verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())
        self.assertFalse(ok)
        self.assertEqual(sum("protocolo_sha256 difere do inicio da coorte" in erro for erro in erros), 2, erros)
        ok, erros = verificar_funil.verificar(sinal_rank_modulo=sinal_rank_correto())
        self.assertTrue(any("sem registro inicio" in erro and erro.startswith("desfechos.jsonl") for erro in erros), erros)
        self.assertEqual(self.cli()[0], 1)

    def test_desfechos_adulterado_falha(self):
        self.run_completa()
        caminho = comum.caminho_dados("descoberta", "desfechos.jsonl")
        for indice in range(2):
            cadeia.acrescentar(caminho, {"tipo": "desfecho", "indice": indice})
        self.reescrever_linha(caminho, 0, lambda linha: linha.replace('"indice":0', '"indice":5'))
        ok, erros = verificar_funil.verificar()
        self.assertFalse(ok)
        self.assertTrue(any(erro.startswith("desfechos.jsonl") for erro in erros), erros)

    def test_u_t_trocado_depois_da_run_falha(self):
        run_id = self.run_completa()
        _sha, membros = descobrir.ler_u_t(run_id)
        conteudo = "".join(comum.json_canonico(membro) + "\n" for membro in membros[:-1]).encode("utf-8")
        with gzip.open(descobrir.caminho_u_t(run_id), "wb") as saida:
            saida.write(conteudo)
        ok, erros = verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())
        self.assertFalse(ok)
        self.assertTrue(any("sha256 do u_t" in erro for erro in erros), erros)


class TesteControlesESeed(BaseVerificacao):
    def test_da12_controles_que_nao_reproduzem_falham(self):
        cenario = CenarioFalso(tokens_padrao())
        cenario.controles_errados = True
        run_id = self.run_completa(cenario)
        ok, erros = verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())
        self.assertFalse(ok)
        self.assertTrue(any("controle_pre" in erro and "seed" in erro for erro in erros), erros)

    def test_controles_reproduzem_com_sinal_rank_padrao(self):
        run_id = self.run_completa()
        ok, erros = verificar_funil.verificar(run_id)
        self.assertTrue(ok, erros)

    def test_seed_que_nao_reproduz_falha(self):
        self.run_completa()
        sha = protocolo_descoberta.carregar()[1]
        cadeia.acrescentar(descobrir.caminho_execucoes(), self.inicio_fabricado(sha, "2026-12-20T00:00:00Z", seed="0" * 64))
        ok, erros = verificar_funil.verificar(sinal_rank_modulo=sinal_rank_correto())
        self.assertFalse(ok)
        self.assertTrue(any("seed não reproduz" in erro for erro in erros), erros)

    def test_sem_sinal_rank_falha_fechado(self):
        run_id = self.run_completa()
        original = verificar_funil._importar_sinal_rank
        verificar_funil._importar_sinal_rank = lambda: None
        self.addCleanup(setattr, verificar_funil, "_importar_sinal_rank", original)
        ok, erros = verificar_funil.verificar(run_id)
        self.assertFalse(ok)
        self.assertTrue(any("sinal_rank indisponível" in erro for erro in erros), erros)


class TesteDa2Protocolo(BaseVerificacao):
    def test_run_com_outro_hash_depois_do_congelamento_falha(self):
        cenario = CenarioFalso(tokens_padrao())
        confirmado = self.protocolo_modificado(provisorios=[])
        self.assertEqual(self.rodar(cenario, "congelar", "--confirmo", caminho_protocolo=confirmado)[0], 0)
        self.run_completa(cenario, confirmado)
        self.assertTrue(verificar_funil.verificar(sinal_rank_modulo=sinal_rank_correto())[0])
        outro = "ab" * 32
        cadeia.acrescentar(descobrir.caminho_execucoes(), self.inicio_fabricado(outro, "2026-12-20T00:00:00Z"))
        ok, erros = verificar_funil.verificar(sinal_rank_modulo=sinal_rank_correto())
        self.assertFalse(ok)
        self.assertTrue(any("alterado depois do congelamento" in erro for erro in erros), erros)

    def test_medir_com_outro_hash_nao_viola_o_congelamento(self):
        cenario = CenarioFalso(tokens_padrao())
        self.assertEqual(self.rodar(cenario, "congelar", "--confirmo", caminho_protocolo=self.protocolo_modificado(provisorios=[]))[0], 0)
        outro = "cd" * 32
        medir = self.inicio_fabricado(outro, "2026-12-20T00:00:00Z")
        medir["flags"]["medir"] = True
        cadeia.acrescentar(descobrir.caminho_execucoes(), medir)
        erros = verificar_funil.verificar_congelamento(cadeia.ler(descobrir.caminho_execucoes()))
        self.assertEqual(erros, [])

    def test_protocolo_congelado_no_arquivo_e_alterado_e_recusado(self):
        congelado = self.protocolo_modificado()
        conteudo = json.loads(congelado.read_text(encoding="utf-8"))
        conteudo["estado"] = "congelado"
        conteudo["congelado_em"] = "2026-12-01T00:00:00Z"
        conteudo["provisorios"] = []
        congelado.write_text(json.dumps(conteudo, ensure_ascii=False, indent=1), encoding="utf-8")
        cenario = CenarioFalso(tokens_padrao())
        codigo, saida = self.rodar(cenario, "tudo", caminho_protocolo=congelado)
        self.assertEqual(codigo, 0, saida)
        inicio = [registro for registro in self.execucoes() if registro.get("tipo") == "inicio"][0]
        self.assertTrue(inicio["protocolo_congelado"])
        conteudo["gate"]["top_k"] = 10
        alterado = congelado.with_name("alterado.json")
        alterado.write_text(json.dumps(conteudo, ensure_ascii=False, indent=1), encoding="utf-8")
        self.definir_agora("2026-12-20T12:00:00Z")
        codigo, saida = self.rodar(cenario, "tudo", caminho_protocolo=alterado)
        self.assertEqual(codigo, 1)
        self.assertIn("v2", saida)
        fabricado = self.inicio_fabricado(protocolo_descoberta.carregar(alterado)[1], "2026-12-21T00:00:00Z", protocolo_congelado=True)
        cadeia.acrescentar(descobrir.caminho_execucoes(), fabricado)
        ok, erros = verificar_funil.verificar(sinal_rank_modulo=sinal_rank_correto())
        self.assertFalse(ok)
        self.assertTrue(any("congelado com hash diferente" in erro for erro in erros), erros)

    def test_linha_de_candidatos_com_outro_hash_falha(self):
        run_id = self.run_completa()
        descobrir.acrescentar_lote(
            descobrir.caminho_candidatos(),
            [{"tipo": "disposicao", "asset_key": "arbitrum:" + "0" * 40, "motivo": "outro", "registrado_em": "2026-12-08T00:00:00Z", "run_id": run_id, "protocolo_sha256": "ef" * 32}],
        )
        ok, erros = verificar_funil.verificar(run_id, sinal_rank_modulo=sinal_rank_correto())
        self.assertFalse(ok)
        self.assertTrue(any("hash de protocolo diferente" in erro for erro in erros), erros)


class TesteAcrescentarLote(BaseVerificacao):
    def test_lote_mantem_a_cadeia_compativel_com_o_nucleo(self):
        caminho = comum.caminho_dados("descoberta", "lote.jsonl")
        cadeia.acrescentar(caminho, {"indice": 0})
        descobrir.acrescentar_lote(caminho, [{"indice": 1}, {"indice": 2}])
        cadeia.acrescentar(caminho, {"indice": 3})
        valido, erros = cadeia.verificar(caminho)
        self.assertTrue(valido, erros)
        self.assertEqual([registro["seq"] for registro in cadeia.ler(caminho)], [1, 2, 3, 4])
        with self.assertRaises(ValueError):
            descobrir.acrescentar_lote(caminho, [{"seq": 9}])
