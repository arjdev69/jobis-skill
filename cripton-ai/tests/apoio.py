from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional

RAIZ_SKILL = Path(__file__).resolve().parent.parent
PASTA_SCRIPTS = RAIZ_SKILL / "scripts"
PASTA_FIXTURES = RAIZ_SKILL / "tests" / "fixtures"
AGORA_PADRAO = "2026-12-07T12:00:00Z"

if str(PASTA_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(PASTA_SCRIPTS))

_VARIAVEIS = ("CRIPTON_DATA", "CRIPTON_AGORA", "CRIPTON_OFFLINE", "CRIPTON_FIXTURES")


class CasoComDados(unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self._temporario = tempfile.TemporaryDirectory(prefix="cripton-teste-")
        self._ambiente_anterior = {nome: os.environ.get(nome) for nome in _VARIAVEIS}
        os.environ["CRIPTON_DATA"] = self._temporario.name
        os.environ["CRIPTON_AGORA"] = AGORA_PADRAO
        os.environ.pop("CRIPTON_OFFLINE", None)
        os.environ.pop("CRIPTON_FIXTURES", None)
        self.dados = Path(self._temporario.name).resolve()

    def tearDown(self) -> None:
        for nome, anterior in self._ambiente_anterior.items():
            if anterior is None:
                os.environ.pop(nome, None)
            else:
                os.environ[nome] = anterior
        self._temporario.cleanup()
        super().tearDown()

    def definir_agora(self, instante_utc: str) -> None:
        os.environ["CRIPTON_AGORA"] = instante_utc

    def isolar_dados_em_pasta_exclusiva(self) -> Path:
        exclusiva = Path(tempfile.mkdtemp(prefix="cripton-exclusiva-")).resolve()
        self.addCleanup(_remover_arvore, exclusiva)
        self.dados = exclusiva / "data"
        self.dados.mkdir()
        os.environ["CRIPTON_DATA"] = str(self.dados)
        return exclusiva

    def criar_fixtures(self, respostas: List[Dict[str, Any]], nome: str = "fx") -> Path:
        pasta = Path(tempfile.mkdtemp(prefix="fixtures-", dir=str(self.dados.parent)))
        self.addCleanup(_remover_arvore, pasta)
        (pasta / "manifest.json").write_text(json.dumps({"respostas": respostas}), encoding="utf-8")
        return pasta


def _remover_arvore(pasta: Path) -> None:
    import shutil

    shutil.rmtree(pasta, ignore_errors=True)


def fixture(*partes: str) -> Path:
    return PASTA_FIXTURES.joinpath(*partes)


def carregar_fixture(*partes: str) -> Any:
    return json.loads(fixture(*partes).read_text(encoding="utf-8"))


def resposta_fixture(url: str, dados: Any = None, status: int = 200, metodo: str = "GET", corpo: Optional[Any] = None, arquivo: Optional[str] = None) -> Dict[str, Any]:
    entrada: Dict[str, Any] = {"metodo": metodo, "url": url, "corpo": corpo, "status": status}
    if arquivo is not None:
        entrada["arquivo"] = arquivo
    else:
        entrada["dados"] = dados
    return entrada
