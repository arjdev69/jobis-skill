from __future__ import annotations

from typing import Any, Callable, Dict

from test_gate import CasoGate, Cenario

from comum import REDES
import descobrir
import gate
import http_util


class ClienteComRpcsRecusadas:
    def __init__(self, cliente: Any, recusas: Dict[str, Callable[[str], Exception]]):
        self._cliente = cliente
        self._recusas = recusas

    def post_json(self, url: str, corpo: Any, **opcoes: Any) -> Any:
        if url in self._recusas:
            raise self._recusas[url](url)
        return self._cliente.post_json(url, corpo, **opcoes)

    def __getattr__(self, nome: str) -> Any:
        return getattr(self._cliente, nome)


def fora_da_allowlist(url: str) -> Exception:
    return http_util.HostNaoPermitido(f"host fora da allowlist deste comando: {url}")


def erro_de_rede(url: str) -> Exception:
    return http_util.ErroHttp(503, url)


class TesteG3fAllowlistNasRpcsDoG0(CasoGate):
    def rodar_com_recusas(self, rede: str, recusas: Dict[str, Callable[[str], Exception]]) -> Dict[str, Any]:
        cenario = Cenario(rede=rede)
        cliente = ClienteComRpcsRecusadas(self.cliente_de(cenario.respostas()), recusas)
        return self.rodar(cenario, cliente=cliente)

    def test_todas_as_rpcs_fora_da_allowlist_dao_nv_host_nao_permitido_sem_reavaliacao(self):
        for rede in ("ethereum", "bsc"):
            with self.subTest(rede=rede):
                recusas = {url: fora_da_allowlist for url in REDES[rede]["rpcs"]}
                resultado = self.rodar_com_recusas(rede, recusas)
                g0 = resultado["etapas"]["G0"]
                self.assertEqual(g0["nao_verificado"], [gate.NV_HOST_NAO_PERMITIDO], g0)
                self.assertIn(gate.NV_HOST_NAO_PERMITIDO, resultado["nao_verificado"])
                self.assertNotIn(gate.NV_ERRO_REDE, resultado["nao_verificado"])
                self.assertEqual(resultado["nv_transitorios"], {})
                self.assertFalse(descobrir.nv_reavaliavel(resultado))
                self.assertFalse(descobrir.tem_falha_de_rede(resultado))

    def test_rpc_fora_da_allowlist_junto_de_falha_de_rede_continua_nv_erro_rede(self):
        rpcs = REDES["bsc"]["rpcs"]
        self.assertGreaterEqual(len(rpcs), 2)
        recusas = {rpcs[0]: fora_da_allowlist}
        recusas.update({url: erro_de_rede for url in rpcs[1:]})
        resultado = self.rodar_com_recusas("bsc", recusas)
        g0 = resultado["etapas"]["G0"]
        self.assertEqual(g0["nao_verificado"], [gate.NV_ERRO_REDE], g0)
        self.assertTrue(descobrir.nv_reavaliavel(resultado))

    def test_falha_so_de_rede_nas_rpcs_continua_nv_erro_rede(self):
        recusas = {url: erro_de_rede for url in REDES["bsc"]["rpcs"]}
        resultado = self.rodar_com_recusas("bsc", recusas)
        self.assertEqual(resultado["etapas"]["G0"]["nao_verificado"], [gate.NV_ERRO_REDE])
        self.assertTrue(descobrir.nv_reavaliavel(resultado))
