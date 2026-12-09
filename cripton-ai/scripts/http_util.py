from __future__ import annotations

import gzip
import json
import os
import socket
import string
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from comum import REDES, agora_utc, caminho_dados, gravar_json, hoje_utc, json_canonico, numero, sha256_bytes, sha256_texto, substituir_atomicamente

PROVEDOR_POR_HOST: Dict[str, str] = {
    "api.coingecko.com": "coingecko",
    "api.llama.fi": "defillama",
    "api.dexscreener.com": "dexscreener",
    "api.gopluslabs.io": "goplus",
    "api.honeypot.is": "honeypot",
    "sourcify.dev": "sourcify",
    "api.frankfurter.dev": "frankfurter",
}
for _dados_rede in REDES.values():
    for _url_rpc in _dados_rede["rpcs"]:
        PROVEDOR_POR_HOST[urllib.parse.urlparse(_url_rpc).hostname] = "rpc"

HOSTS_TODOS = frozenset(PROVEDOR_POR_HOST)
HOSTS_DESCOBERTA = frozenset(host for host, provedor in PROVEDOR_POR_HOST.items() if provedor != "frankfurter")

INTERVALO_MINIMO_S = {
    "coingecko": 13.0,
    "defillama": 2.0,
    "dexscreener": 0.25,
    "dexscreener_orders": 1.1,
    "goplus": 9.5,
    "honeypot": 1.0,
    "sourcify": 0.5,
    "rpc": 0.2,
    "frankfurter": 0.5,
}
ESPERAS_APOS_LIMITE_S = (30.0, 75.0)
LIMITES_SEGUIDOS_PARA_PARAR = 2
ESPERA_APOS_FALHA_DE_REDE_S = 5.0
USER_AGENT = "cripton/0.1"
CODIGO_LIMITE_GOPLUS = 4029
CODES_GOPLUS_FORA_DO_CACHE = frozenset({2, 5000})
CODIGOS_LIMITE_JSONRPC = frozenset({-32005, -32029})
MENSAGEM_OFFLINE_SEM_FIXTURES = "CRIPTON_OFFLINE=1 exige CRIPTON_FIXTURES com a pasta de fixtures (manifest.json)"
CODIGO_JSONRPC_REVERT = 3
SELETOR_ERRO_ABI = "0x08c379a0"
ARQUIVO_RITMO = ("cache", "ritmo.json")
DETALHE_REDIRECIONAMENTO_FORA_DA_ALLOWLIST = "redirecionamento para host fora da allowlist deste comando: {host}"
DETALHE_REDIRECIONAMENTO_COM_DESTINO_INVALIDO = "redirecionamento com destino inválido"
_ATRIBUTO_DESTINO_ENTREGUE_AO_OPENER = "cripton_destino_entregue_ao_opener"


class HostNaoPermitido(Exception):
    pass


class ErroConfiguracao(ValueError):
    pass


class HostParado(Exception):
    def __init__(self, host: str):
        super().__init__(f"host parado apos limites seguidos: {host}")
        self.host = host


class ErroHttp(Exception):
    def __init__(self, status: Optional[int], url: str, detalhe: str = ""):
        super().__init__(f"HTTP {status} em {url} {detalhe}".strip())
        self.status = status
        self.url = url
        self.detalhe = detalhe


class RedirecionamentoForaDaAllowlist(HostNaoPermitido, ErroHttp):
    def __init__(self, status: Optional[int], url: str, host_destino: str):
        ErroHttp.__init__(self, status, url, DETALHE_REDIRECIONAMENTO_FORA_DA_ALLOWLIST.format(host=host_destino))
        self.host_destino = host_destino


class _RedirecionamentoComDestinoInvalido(ErroHttp):
    def __init__(self, status: Optional[int], url: str):
        super().__init__(status, url, DETALHE_REDIRECIONAMENTO_COM_DESTINO_INVALIDO)


def nome_sem_distinguir_erro_http(erro: BaseException) -> str:
    return ErroHttp.__name__ if isinstance(erro, ErroHttp) else type(erro).__name__


@dataclass
class Resposta:
    url: str
    host: str
    provedor: str
    status: int
    dados: Any
    sha256: str
    observed_at: str
    de_cache: bool


def provedor_de(url: str) -> Tuple[str, str]:
    partes = urllib.parse.urlparse(url)
    host = (partes.hostname or "").lower()
    if partes.scheme != "https" or host not in PROVEDOR_POR_HOST:
        raise HostNaoPermitido(f"host fora da allowlist: {host or url}")
    return host, PROVEDOR_POR_HOST[host]


class _RedirecionamentoNoMesmoHost(urllib.request.HTTPRedirectHandler):
    def __init__(self, validar: Callable[[str], Tuple[str, str]]):
        super().__init__()
        self._validar = validar

    def _destino_aceito(self, origem: str, destino: str) -> bool:
        partes = urllib.parse.urlparse(destino)
        if partes.scheme != "https" or partes.netloc.lower() != urllib.parse.urlparse(origem).netloc.lower():
            return False
        try:
            self._validar(destino)
        except HostNaoPermitido:
            return False
        return True

    def _host_fora_da_allowlist(self, destino: str) -> Optional[str]:
        try:
            partes = urllib.parse.urlparse(destino)
            host = partes.hostname
        except ValueError:
            return None
        if not host:
            return None
        try:
            self._validar(partes._replace(scheme="https").geturl())
        except HostNaoPermitido:
            return host
        return None

    def _destino_do_cabecalho(self, pedido, cabecalhos) -> Optional[str]:
        if "location" in cabecalhos:
            bruto = cabecalhos["location"]
        elif "uri" in cabecalhos:
            bruto = cabecalhos["uri"]
        else:
            return None
        try:
            partes = urllib.parse.urlparse(bruto)
            if not partes.path and partes.netloc:
                partes = partes._replace(path="/")
            destino = urllib.parse.quote(urllib.parse.urlunparse(partes), encoding="iso-8859-1", safe=string.punctuation)
            return urllib.parse.urljoin(pedido.full_url, destino)
        except ValueError:
            return None

    def _recusar_destino_fora_da_allowlist(self, pedido, arquivo, codigo, destino: Optional[str]) -> None:
        host_fora = self._host_fora_da_allowlist(destino) if destino is not None else None
        if host_fora is None:
            return
        if arquivo is not None:
            arquivo.close()
        raise RedirecionamentoForaDaAllowlist(codigo, pedido.full_url, host_fora)

    def _tratar_com_destino_invalido_como_erro_http(self, tratar, pedido, arquivo, codigo, mensagem, cabecalhos):
        setattr(pedido, _ATRIBUTO_DESTINO_ENTREGUE_AO_OPENER, False)
        try:
            return tratar(pedido, arquivo, codigo, mensagem, cabecalhos)
        except ValueError:
            if getattr(pedido, _ATRIBUTO_DESTINO_ENTREGUE_AO_OPENER, False):
                raise
            if arquivo is not None:
                arquivo.close()
            raise _RedirecionamentoComDestinoInvalido(codigo, pedido.full_url) from None

    def _seguir_302(self, pedido, arquivo, codigo, mensagem, cabecalhos):
        self._recusar_destino_fora_da_allowlist(pedido, arquivo, codigo, self._destino_do_cabecalho(pedido, cabecalhos))
        return super().http_error_302(pedido, arquivo, codigo, mensagem, cabecalhos)

    def http_error_302(self, pedido, arquivo, codigo, mensagem, cabecalhos):
        return self._tratar_com_destino_invalido_como_erro_http(self._seguir_302, pedido, arquivo, codigo, mensagem, cabecalhos)

    http_error_301 = http_error_303 = http_error_307 = http_error_302

    def http_error_308(self, pedido, arquivo, codigo, mensagem, cabecalhos):
        self._recusar_destino_fora_da_allowlist(pedido, arquivo, codigo, self._destino_do_cabecalho(pedido, cabecalhos))
        seguir_da_versao = getattr(super(), "http_error_308", None)
        if seguir_da_versao is None:
            return None
        return self._tratar_com_destino_invalido_como_erro_http(seguir_da_versao, pedido, arquivo, codigo, mensagem, cabecalhos)

    def redirect_request(self, pedido, arquivo, codigo, mensagem, cabecalhos, nova_url):
        self._recusar_destino_fora_da_allowlist(pedido, arquivo, codigo, nova_url)
        if not self._destino_aceito(pedido.full_url, nova_url):
            return None
        novo_pedido = super().redirect_request(pedido, arquivo, codigo, mensagem, cabecalhos, nova_url)
        if novo_pedido is not None:
            setattr(pedido, _ATRIBUTO_DESTINO_ENTREGUE_AO_OPENER, True)
        return novo_pedido


def _chave_de_ritmo(provedor: str, url: str) -> str:
    if provedor == "dexscreener" and urllib.parse.urlparse(url).path.startswith("/orders"):
        return "dexscreener_orders"
    return provedor


def _chave_de_parada(host: str, provedor: str, url: str) -> str:
    if _chave_de_ritmo(provedor, url) == "dexscreener_orders":
        return host + "/orders"
    return host


def _decodificar(bruto: bytes) -> Any:
    if not bruto:
        return None
    try:
        return json.loads(bruto.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def eh_limite_jsonrpc(dados: Any) -> bool:
    erro = dados.get("error") if isinstance(dados, dict) else None
    if not isinstance(erro, dict):
        return False
    codigo = erro.get("code")
    if isinstance(codigo, int) and not isinstance(codigo, bool) and codigo in CODIGOS_LIMITE_JSONRPC:
        return True
    mensagem = erro.get("message")
    if not isinstance(mensagem, str) or "rate limit" not in mensagem.lower():
        return False
    return not _motivo_escrito_pelo_contrato(erro, codigo)


def _motivo_escrito_pelo_contrato(erro: Dict[str, Any], codigo: Any) -> bool:
    if codigo == CODIGO_JSONRPC_REVERT:
        return True
    dados_do_erro = erro.get("data")
    return isinstance(dados_do_erro, str) and dados_do_erro.lower().startswith(SELETOR_ERRO_ABI)


def eh_limite(provedor: str, status: Optional[int], dados: Any) -> bool:
    if status == 429:
        return True
    if provedor == "goplus" and isinstance(dados, dict) and dados.get("code") == CODIGO_LIMITE_GOPLUS:
        return True
    return eh_limite_jsonrpc(dados)


def guardavel_no_cache(provedor: str, dados: Any) -> bool:
    if provedor != "goplus" or not isinstance(dados, dict):
        return True
    return numero(dados.get("code")) not in CODES_GOPLUS_FORA_DO_CACHE


def _campo_de_limite(status: Optional[int], dados: Any) -> str:
    if status == 429:
        return "limites_429"
    if eh_limite_jsonrpc(dados):
        return "limites_jsonrpc"
    return "limites_4029"


def validar_pasta_de_fixtures(pasta: Any) -> Path:
    caminho = Path(pasta).expanduser()
    if not caminho.is_dir():
        raise ErroConfiguracao(f"pasta de fixtures inexistente: {caminho}")
    arquivo = caminho / "manifest.json"
    if not arquivo.is_file():
        raise ErroConfiguracao(f"pasta de fixtures sem manifest.json: {caminho}")
    try:
        manifesto = json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as erro:
        raise ErroConfiguracao(f"manifest.json ilegível em {caminho}: {type(erro).__name__}")
    _roteiro_do_manifesto(manifesto, caminho)
    return caminho.resolve()


def _passo_valido(passo: Any) -> bool:
    if not isinstance(passo, dict):
        return False
    if "arquivo" in passo and not isinstance(passo["arquivo"], str):
        return False
    status = passo.get("status", 200)
    return isinstance(status, int) and not isinstance(status, bool)


def _arquivo_da_fixture_existe(pasta: Path, arquivo: str) -> bool:
    try:
        raiz = Path(pasta).resolve()
        alvo = (raiz / arquivo).resolve()
        return alvo.is_relative_to(raiz) and alvo.is_file()
    except (OSError, ValueError, RuntimeError):
        return False


def _roteiro_do_manifesto(manifesto: Any, caminho: Path) -> Dict[Tuple[str, str, str], List[dict]]:
    fora_do_formato = ErroConfiguracao(f"manifest.json fora do formato em {caminho}")
    if not isinstance(manifesto, dict):
        raise fora_do_formato
    respostas = manifesto.get("respostas", [])
    if not isinstance(respostas, list):
        raise fora_do_formato
    roteiro: Dict[Tuple[str, str, str], List[dict]] = {}
    for entrada in respostas:
        if not isinstance(entrada, dict) or not isinstance(entrada.get("url"), str) or not isinstance(entrada.get("metodo", "GET"), str):
            raise fora_do_formato
        sequencia = entrada.get("sequencia") or [entrada]
        if not isinstance(sequencia, list) or not all(_passo_valido(passo) for passo in sequencia):
            raise fora_do_formato
        for passo in sequencia:
            if "arquivo" in passo and not _arquivo_da_fixture_existe(caminho, passo["arquivo"]):
                raise ErroConfiguracao(f"manifest.json cita arquivo ausente ou fora da pasta em {caminho}: {passo['arquivo'][:80]!r}")
        try:
            chave = (entrada.get("metodo", "GET").upper(), entrada["url"], json_canonico(entrada.get("corpo")))
        except (TypeError, ValueError):
            raise fora_do_formato
        roteiro[chave] = sequencia
    return roteiro


class _Fixtures:
    def __init__(self, pasta: Path):
        self.pasta = validar_pasta_de_fixtures(pasta)
        manifesto = json.loads((self.pasta / "manifest.json").read_text(encoding="utf-8"))
        self._roteiro: Dict[Tuple[str, str, str], List[dict]] = _roteiro_do_manifesto(manifesto, self.pasta)
        self._consumidas: Dict[Tuple[str, str, str], int] = {}

    def responder(self, metodo: str, url: str, corpo: Any) -> Tuple[int, bytes]:
        chave = (metodo.upper(), url, json_canonico(corpo))
        if chave not in self._roteiro:
            raise ErroHttp(None, url, "sem fixture para a URL")
        sequencia = self._roteiro[chave]
        indice = min(self._consumidas.get(chave, 0), len(sequencia) - 1)
        self._consumidas[chave] = self._consumidas.get(chave, 0) + 1
        passo = sequencia[indice]
        if "arquivo" in passo:
            bruto = (self.pasta / passo["arquivo"]).read_bytes()
        elif "dados" in passo:
            bruto = json.dumps(passo["dados"], ensure_ascii=False).encode("utf-8")
        else:
            bruto = b""
        return int(passo.get("status", 200)), bruto


class Cliente:
    def __init__(
        self,
        offline: bool = False,
        fixtures: Optional[Path] = None,
        hosts_permitidos: Optional[Iterable[str]] = None,
        usar_cache: bool = True,
        guardar_bruto: bool = True,
        dormir: Optional[Callable[[float], None]] = None,
        relogio: Callable[[], float] = time.monotonic,
        esperas: Tuple[float, ...] = ESPERAS_APOS_LIMITE_S,
        parar_em: int = LIMITES_SEGUIDOS_PARA_PARAR,
        relogio_parede: Callable[[], float] = time.time,
    ):
        self.offline = offline
        self._fixtures = _Fixtures(fixtures) if offline and fixtures else None
        if offline and self._fixtures is None:
            raise ErroConfiguracao("modo offline exige pasta de fixtures com manifest.json")
        self.hosts_permitidos = frozenset(hosts_permitidos) if hosts_permitidos is not None else HOSTS_TODOS
        self.usar_cache = usar_cache and not offline
        self.guardar_bruto = guardar_bruto
        self.dormir = dormir if dormir is not None else ((lambda _segundos: None) if offline else time.sleep)
        self.relogio = relogio
        self.relogio_parede = relogio_parede
        self.esperas = esperas
        self.parar_em = parar_em
        self._ultima_chamada: Dict[str, float] = {}
        self._parados: Dict[str, bool] = {}
        self._estatisticas: Dict[str, Dict[str, Any]] = {}
        self._opener = urllib.request.build_opener(_RedirecionamentoNoMesmoHost(self._validar))

    @classmethod
    def do_ambiente(cls, **opcoes: Any) -> "Cliente":
        if os.environ.get("CRIPTON_OFFLINE") == "1":
            if not os.environ.get("CRIPTON_FIXTURES"):
                raise ErroConfiguracao(MENSAGEM_OFFLINE_SEM_FIXTURES)
            opcoes.setdefault("offline", True)
            opcoes.setdefault("fixtures", validar_pasta_de_fixtures(os.environ["CRIPTON_FIXTURES"]))
        return cls(**opcoes)

    def _contar(self, host: str, campo: str, incremento: int = 1) -> None:
        registro = self._estatisticas.setdefault(
            host, {"chamadas": 0, "cache": 0, "limites_429": 0, "limites_4029": 0, "limites_jsonrpc": 0, "erros": 0, "parado": False}
        )
        registro[campo] = registro.get(campo, 0) + incremento

    def estatisticas(self) -> Dict[str, Dict[str, Any]]:
        return json.loads(json.dumps(self._estatisticas))

    def hosts_usados(self) -> List[str]:
        return sorted(self._estatisticas)

    def hosts_parados(self) -> List[str]:
        return sorted(host for host, parado in self._parados.items() if parado)

    def esta_parado(self, url_ou_host: str) -> bool:
        host = urllib.parse.urlparse(url_ou_host).hostname or url_ou_host
        return bool(self._parados.get(host))

    def _validar(self, url: str) -> Tuple[str, str]:
        host, provedor = provedor_de(url)
        if host not in self.hosts_permitidos:
            raise HostNaoPermitido(f"host fora da allowlist deste comando: {host}")
        return host, provedor

    def _ler_ritmo(self) -> Optional[Dict[str, Any]]:
        caminho = caminho_dados(*ARQUIVO_RITMO)
        if not caminho.exists():
            return {}
        try:
            registro = json.loads(caminho.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        return registro if isinstance(registro, dict) else None

    def _decorrido_desde_outro_processo(self, chave_ritmo: str) -> Optional[float]:
        registro = self._ler_ritmo()
        if registro is None:
            return 0.0
        instante = registro.get(chave_ritmo)
        if isinstance(instante, bool) or not isinstance(instante, (int, float)):
            return None
        return max(self.relogio_parede() - float(instante), 0.0)

    def _registrar_ritmo(self, chave_ritmo: str) -> None:
        registro = self._ler_ritmo() or {}
        registro[chave_ritmo] = self.relogio_parede()
        gravar_json(caminho_dados(*ARQUIVO_RITMO), registro)

    def _aguardar_vez(self, chave_ritmo: str) -> None:
        if self.offline:
            return
        intervalo = INTERVALO_MINIMO_S.get(chave_ritmo, 1.0)
        anterior = self._ultima_chamada.get(chave_ritmo)
        decorrido = self.relogio() - anterior if anterior is not None else self._decorrido_desde_outro_processo(chave_ritmo)
        if decorrido is not None:
            restante = intervalo - decorrido
            if restante > 0:
                self.dormir(restante)
        self._ultima_chamada[chave_ritmo] = self.relogio()
        self._registrar_ritmo(chave_ritmo)

    def _caminho_cache(self, chave: str) -> Path:
        return caminho_dados("cache", hoje_utc(), chave + ".json.gz")

    def _ler_cache(self, chave: str) -> Optional[dict]:
        caminho = self._caminho_cache(chave)
        if not caminho.exists():
            return None
        with gzip.open(caminho, "rt", encoding="utf-8") as entrada:
            return json.load(entrada)

    def _gravar_cache(self, chave: str, conteudo: dict) -> None:
        with substituir_atomicamente(self._caminho_cache(chave), binario=True) as arquivo:
            with gzip.open(arquivo, "wt", encoding="utf-8") as saida:
                json.dump(conteudo, saida, ensure_ascii=False)

    def _gravar_bruto(self, sha: str, bruto: bytes) -> None:
        caminho = caminho_dados("raw", sha + ".json.gz")
        if caminho.exists():
            return
        with substituir_atomicamente(caminho, binario=True) as arquivo:
            with gzip.open(arquivo, "wb") as saida:
                saida.write(bruto)

    def _executar_rede(self, metodo: str, url: str, corpo: Any, timeout: float) -> Tuple[int, bytes]:
        cabecalhos = {"User-Agent": USER_AGENT, "Accept": "application/json", "Accept-Encoding": "gzip"}
        dados_envio = None
        if corpo is not None:
            dados_envio = json.dumps(corpo).encode("utf-8")
            cabecalhos["Content-Type"] = "application/json"
        pedido = urllib.request.Request(url, data=dados_envio, headers=cabecalhos, method=metodo)
        tentativas = 2
        for tentativa in range(tentativas):
            try:
                with self._opener.open(pedido, timeout=timeout) as resposta:
                    bruto = resposta.read()
                    if resposta.headers.get("Content-Encoding") == "gzip":
                        bruto = gzip.decompress(bruto)
                    return resposta.status, bruto
            except urllib.error.HTTPError as erro:
                bruto = erro.read() or b""
                if erro.headers and erro.headers.get("Content-Encoding") == "gzip":
                    try:
                        bruto = gzip.decompress(bruto)
                    except OSError:
                        pass
                return erro.code, bruto
            except (urllib.error.URLError, socket.timeout, ConnectionError, TimeoutError) as erro:
                if tentativa == tentativas - 1:
                    raise ErroHttp(None, url, f"falha de rede: {type(erro).__name__}")
                self.dormir(ESPERA_APOS_FALHA_DE_REDE_S)
        raise ErroHttp(None, url, "falha de rede")

    def _executar(self, metodo: str, url: str, corpo: Any, timeout: float) -> Tuple[int, bytes]:
        if self.offline:
            return self._fixtures.responder(metodo, url, corpo)
        return self._executar_rede(metodo, url, corpo, timeout)

    def requisitar(
        self,
        metodo: str,
        url: str,
        corpo: Any = None,
        cache: bool = True,
        timeout: float = 30.0,
        aceitar_status: Tuple[int, ...] = (200,),
        guardar_bruto: Optional[bool] = None,
    ) -> Resposta:
        host, provedor = self._validar(url)
        chave_cache = sha256_texto(f"{metodo.upper()} {url} {json_canonico(corpo) if corpo is not None else ''}")
        if cache and self.usar_cache:
            guardado = self._ler_cache(chave_cache)
            if guardado is not None:
                self._contar(host, "cache")
                return Resposta(url, host, provedor, guardado["status"], guardado["dados"], guardado["sha256"], guardado["observed_at"], True)
        parada = _chave_de_parada(host, provedor, url)
        if self._parados.get(host) or self._parados.get(parada):
            raise HostParado(parada)
        limites_seguidos = 0
        while True:
            self._aguardar_vez(_chave_de_ritmo(provedor, url))
            try:
                status, bruto = self._executar(metodo.upper(), url, corpo, timeout)
            except RedirecionamentoForaDaAllowlist as erro:
                self._contar(host, "chamadas")
                self._contar(host, "erros")
                raise RedirecionamentoForaDaAllowlist(erro.status, url, erro.host_destino) from erro
            except _RedirecionamentoComDestinoInvalido as erro:
                self._contar(host, "chamadas")
                self._contar(host, "erros")
                raise ErroHttp(erro.status, url, DETALHE_REDIRECIONAMENTO_COM_DESTINO_INVALIDO) from None
            except ErroHttp:
                self._contar(host, "erros")
                raise
            self._contar(host, "chamadas")
            dados = _decodificar(bruto)
            if eh_limite(provedor, status, dados):
                limites_seguidos += 1
                self._contar(host, _campo_de_limite(status, dados))
                if limites_seguidos >= self.parar_em:
                    self._parados[parada] = True
                    if parada == host:
                        self._estatisticas[host]["parado"] = True
                    raise HostParado(parada)
                self.dormir(self.esperas[min(limites_seguidos - 1, len(self.esperas) - 1)])
                continue
            break
        observed_at = agora_utc()
        sha = sha256_bytes(bruto)
        if status not in aceitar_status:
            self._contar(host, "erros")
            raise ErroHttp(status, url, bruto[:200].decode("utf-8", "replace"))
        deve_guardar = self.guardar_bruto if guardar_bruto is None else guardar_bruto
        if deve_guardar and bruto:
            self._gravar_bruto(sha, bruto)
        resposta = Resposta(url, host, provedor, status, dados, sha, observed_at, False)
        if cache and self.usar_cache and status == 200 and dados is not None and guardavel_no_cache(provedor, dados):
            self._gravar_cache(
                chave_cache,
                {"status": status, "dados": dados, "sha256": sha, "observed_at": observed_at, "url": url},
            )
        return resposta

    def get_json(self, url: str, **opcoes: Any) -> Resposta:
        return self.requisitar("GET", url, None, **opcoes)

    def post_json(self, url: str, corpo: Any, **opcoes: Any) -> Resposta:
        opcoes.setdefault("cache", False)
        return self.requisitar("POST", url, corpo, **opcoes)


def montar_url(base: str, **parametros: Any) -> str:
    filtrados = [(chave, parametros[chave]) for chave in parametros if parametros[chave] is not None]
    if not filtrados:
        return base
    return base + "?" + urllib.parse.urlencode(filtrados, safe=",:")
