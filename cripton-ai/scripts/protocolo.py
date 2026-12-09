from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from comum import RAIZ_SKILL, sha256_bytes

CAMINHO_PADRAO = RAIZ_SKILL / "protocolo" / "protocolo_descoberta_v1.json"


def carregar(caminho: Optional[Path] = None) -> Tuple[Dict[str, Any], str]:
    alvo = Path(caminho) if caminho else CAMINHO_PADRAO
    bruto = alvo.read_bytes()
    return json.loads(bruto.decode("utf-8")), sha256_bytes(bruto)


def esta_congelado(protocolo: Dict[str, Any]) -> bool:
    return protocolo.get("estado") == "congelado" and bool(protocolo.get("congelado_em"))


def hash_curto(sha: str) -> str:
    return sha[:8]
