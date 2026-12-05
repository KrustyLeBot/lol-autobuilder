"""Écrit la version de la release (X.Y.N, calculée par la CI) dans pyproject.toml et src/lolbuilds/__init__.py.

    python packaging/set_version.py 0.6.42
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def set_version(version: str, root: Path = ROOT) -> None:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit(f"version invalide : {version!r} (attendu X.Y.Z)")
    for path, pattern, line in (
        (root / "pyproject.toml", r'(?m)^version = "[^"]*"$', f'version = "{version}"'),
        (root / "src" / "lolbuilds" / "__init__.py", r'(?m)^__version__ = "[^"]*"$', f'__version__ = "{version}"'),
    ):
        text = path.read_text(encoding="utf-8")
        new, count = re.subn(pattern, line, text, count=1)
        if count != 1:
            raise SystemExit(f"version introuvable dans {path.name}")
        path.write_text(new, encoding="utf-8")


if __name__ == "__main__":
    set_version(sys.argv[1])
