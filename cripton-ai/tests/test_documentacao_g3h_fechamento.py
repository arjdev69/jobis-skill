from __future__ import annotations

import contextlib
import io
import unittest
import urllib.request
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

from apoio import RAIZ_SKILL, CasoComDados
from test_correcao_g3h_codigo import cliente_uniforme
from test_decisoes_gate_f import DESTINO_FORA, HOST_FORA, TIPO_DESVIO, URL_ORIGEM, SemRedeReal, cliente_com_rede_falsa

import cenarios
import fundamentos
import gate
import http_util
import linguagem
import quarentena
import universo

INICIO_G3H_NA_SKILL = "- **G3h**"
INICIO_G3H_NA_REFERENCIA = "- Redirecionamento para host fora da allowlist do comando (G3h)"
INICIO_ERRO_HTTP_NA_REFERENCIA = "- Host fora da allowlist grava nos brutos do G3, do G4 e do G5"
TRECHO_HOST_DESTINO_NA_FICHA = "fica inteiro em `erro_http.host_destino` do G3 ou do G4 no `snapshot.json`"
CODIGOS_DE_REDIRECIONAMENTO = (301, 302, 303, 307, 308)
ESQUEMAS_RECUSADOS_PELO_URLLIB = ("gopher", "file", "ws", "data", "javascript")
TRECHO_CODIGOS = "(301, 302, 303, 307 ou 308)"
TRECHO_ESQUEMAS = "em qualquer esquema, inclusive os que o `urllib` recusa antes de seguir (`gopher`, `file`, `ws`, `data`, `javascript`)"
TRECHO_URL_PEDIDA = "a URL pedida pelo chamador, mesmo depois de um redirecionamento no mesmo host,"
TRECHO_308 = "O 308 com destino fora da allowlist vira `RedirecionamentoForaDaAllowlist`. Nos demais casos, vale o `urllib` da versão do Python: no 3.9, que a skill usa, o 308 não é seguido e continua `ErroHttp` 308; a partir do 3.11, o mesmo host com `https` é seguido, como no 302."
URLLIB_SEGUE_308 = hasattr(urllib.request.HTTPRedirectHandler, "http_error_308")
TEXTOS_ANTIGOS_NA_REFERENCIA = ("(301, 302, 303 ou 307)", "a URL de origem", "não trata o 308 como redirecionamento", "O 308 nunca é seguido")
TRECHO_HOST_INVALIDO_NA_REFERENCIA = "nos demais casos ficam `host inválido`"
TRECHO_HOST_INVALIDO_NA_FICHA = "senão fica `host inválido`"
TRECHO_CHAMADORES_COM_ERRO_HTTP = "o `fundamentos.py baixar` e os itens de `erros` do `universo` continuam com `ErroHttp`"
TRECHO_CHAMADORES_COM_O_TIPO = "dos chamadores que já capturavam `HostNaoPermitido`"
HOSTS_GRAVADOS_COMO_VIERAM = (HOST_FORA, "redirecionado.example.com", "192.0.2.10", "2001:db8::1", "a" * 63 + ".invalid")
HOSTS_SUBSTITUIDOS = ("a" * 64 + ".invalid", "rotulo_com_sublinhado.invalid", "host com espaco.invalid", "x." * 127 + "invalid")
ENDERECO_SINTETICO = "0x" + "cd" * 20


def linha_que_comeca_com(caminho: Path, inicio: str) -> str:
    linhas = [linha for linha in caminho.read_text(encoding="utf-8").splitlines() if linha.startswith(inicio)]
    if len(linhas) != 1:
        raise AssertionError(f"{caminho.name}: {len(linhas)} linhas começam com {inicio!r}")
    return linhas[0]


def referencia_da_g3h() -> str:
    return linha_que_comeca_com(RAIZ_SKILL / "references" / "descoberta.md", INICIO_G3H_NA_REFERENCIA)


class TesteDocumentacaoDoRedirecionamentoNoCliente(SemRedeReal, CasoComDados):
    def test_todos_os_codigos_e_os_esquemas_recusados_pelo_urllib_viram_falha_de_allowlist_e_a_referencia_diz_isso(self):
        for codigo in CODIGOS_DE_REDIRECIONAMENTO:
            with self.subTest(codigo=codigo):
                cliente, rede = cliente_com_rede_falsa([], {URL_ORIGEM: (codigo, DESTINO_FORA)})
                with self.assertRaises(http_util.RedirecionamentoForaDaAllowlist) as contexto:
                    cliente.get_json(URL_ORIGEM)
                self.assertEqual((contexto.exception.status, contexto.exception.host_destino), (codigo, HOST_FORA))
                self.assertEqual(rede.pedidos, [URL_ORIGEM])
        for esquema in ESQUEMAS_RECUSADOS_PELO_URLLIB:
            with self.subTest(esquema=esquema):
                cliente, rede = cliente_com_rede_falsa([], {URL_ORIGEM: (302, f"{esquema}://{HOST_FORA}/x")})
                with self.assertRaises(http_util.RedirecionamentoForaDaAllowlist) as contexto:
                    cliente.get_json(URL_ORIGEM)
                self.assertEqual(contexto.exception.host_destino, HOST_FORA)
                self.assertEqual(rede.pedidos, [URL_ORIGEM])
        referencia = referencia_da_g3h()
        self.assertIn(TRECHO_CODIGOS, referencia)
        self.assertIn(TRECHO_ESQUEMAS, referencia)
        self.assertEqual(linguagem.ocorrencias_proibidas(referencia), [])

    @unittest.skipIf(URLLIB_SEGUE_308, "o urllib desta versão segue o 308")
    def test_o_308_no_mesmo_host_nao_e_seguido_no_python_da_skill(self):
        cliente, rede = cliente_com_rede_falsa([], {URL_ORIGEM: (308, URL_ORIGEM + "&passo=2")})
        with self.assertRaises(http_util.ErroHttp) as contexto:
            cliente.get_json(URL_ORIGEM)
        self.assertIs(type(contexto.exception), http_util.ErroHttp)
        self.assertEqual(contexto.exception.status, 308)
        self.assertEqual(rede.pedidos, [URL_ORIGEM])

    def test_a_referencia_descreve_o_308_pela_versao_do_urllib(self):
        referencia = referencia_da_g3h()
        self.assertIn(TRECHO_308, referencia)
        for antigo in TEXTOS_ANTIGOS_NA_REFERENCIA:
            self.assertNotIn(antigo, referencia)

    def test_o_erro_leva_a_url_pedida_mesmo_depois_de_um_redirecionamento_no_mesmo_host_e_a_referencia_diz_isso(self):
        intermediaria = URL_ORIGEM + "&passo=2"
        cliente, rede = cliente_com_rede_falsa([], {URL_ORIGEM: (302, intermediaria), intermediaria: (307, DESTINO_FORA)})
        with self.assertRaises(http_util.RedirecionamentoForaDaAllowlist) as contexto:
            cliente.get_json(URL_ORIGEM)
        self.assertEqual((contexto.exception.status, contexto.exception.url), (307, URL_ORIGEM))
        self.assertEqual(rede.pedidos, [URL_ORIGEM, intermediaria])
        self.assertIn(TRECHO_URL_PEDIDA, referencia_da_g3h())


class TesteDocumentacaoDoHostDeDestino(CasoComDados):
    def test_so_host_valido_ou_ip_literal_e_gravado_como_veio_e_as_referencias_dizem_isso(self):
        for host in HOSTS_GRAVADOS_COMO_VIERAM:
            with self.subTest(host=host):
                gravado = gate._erro_http(http_util.RedirecionamentoForaDaAllowlist(302, URL_ORIGEM, host))
                self.assertEqual(gravado["host_destino"], host)
                self.assertEqual(gravado["detalhe"], http_util.DETALHE_REDIRECIONAMENTO_FORA_DA_ALLOWLIST.format(host=host))
        for host in HOSTS_SUBSTITUIDOS:
            with self.subTest(host=host):
                gravado = gate._erro_http(http_util.RedirecionamentoForaDaAllowlist(302, URL_ORIGEM, host))
                self.assertEqual(gravado["host_destino"], quarentena.HOST_INVALIDO)
                self.assertEqual(gravado["detalhe"], http_util.DETALHE_REDIRECIONAMENTO_FORA_DA_ALLOWLIST.format(host=quarentena.HOST_INVALIDO))
        referencia = linha_que_comeca_com(RAIZ_SKILL / "references" / "descoberta.md", INICIO_ERRO_HTTP_NA_REFERENCIA)
        self.assertIn(TRECHO_HOST_INVALIDO_NA_REFERENCIA, referencia)
        for trecho in ("63 caracteres", "253", "IP literal", "instrução", "segredo"):
            self.assertIn(trecho, referencia)
        itens = [linha for linha in (RAIZ_SKILL / "references" / "ficha.md").read_text(encoding="utf-8").splitlines() if gate.NV_HOST_NAO_PERMITIDO in linha and TRECHO_HOST_DESTINO_NA_FICHA in linha]
        self.assertEqual(len(itens), 1)
        self.assertIn(TRECHO_HOST_INVALIDO_NA_FICHA, itens[0])
        for texto in (referencia, itens[0]):
            self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])


class TesteDocumentacaoDosChamadoresForaDoGate(SemRedeReal, CasoComDados):
    def test_fundamentos_e_universo_continuam_com_erro_http_e_a_documentacao_diz_isso(self):
        cliente, _rede = cliente_uniforme(DESTINO_FORA, http_util.HOSTS_DESCOBERTA)
        saida_de_erro = io.StringIO()
        with mock.patch.object(fundamentos.Cliente, "do_ambiente", return_value=cliente), contextlib.redirect_stderr(saida_de_erro), contextlib.redirect_stdout(io.StringIO()):
            codigo = fundamentos.main(["baixar"])
        self.assertEqual((codigo, saida_de_erro.getvalue()), (3, "DefiLlama indisponivel (ErroHttp); rode de novo mais tarde\n"))
        cliente, _rede = cliente_uniforme(DESTINO_FORA, http_util.HOSTS_DESCOBERTA)
        erros: List[Dict[str, Any]] = []
        self.assertFalse(universo._baixar_token_pairs(cliente, "ethereum", ENDERECO_SINTETICO, {}, {}, erros, []))
        self.assertEqual([(erro["erro"], erro["status"]) for erro in erros], [("ErroHttp", 302)])
        cliente, _rede = cliente_uniforme(DESTINO_FORA)
        self.assertEqual(cenarios.cambio(cliente, "2026-12-01")["usd_brl"]["motivo"], "câmbio indisponível: " + TIPO_DESVIO)
        linha_skill = linha_que_comeca_com(RAIZ_SKILL / "SKILL.md", INICIO_G3H_NA_SKILL)
        referencia = referencia_da_g3h()
        for texto in (linha_skill, referencia):
            self.assertIn(TRECHO_CHAMADORES_COM_ERRO_HTTP, texto)
            self.assertIn(TRECHO_CHAMADORES_COM_O_TIPO, texto)
            self.assertEqual(linguagem.ocorrencias_proibidas(texto), [])
