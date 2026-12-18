"""Fingerprints for new evaluation runs.

`dataset_fingerprint` hashes a declared case list. It does not identify the
application. `implementation_fingerprint` hashes the application, SDK, SQL
migrations, dependency manifests, and benchmark sources that are present in
this working tree. It does not hash secrets, virtual environments, site-packages, caches,
generated reports, pitch decks, or videos. A Git commit by itself does not
cover uncommitted files. The frontend hash is separate because an API
benchmark does not execute the dashboard.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_TEXT_SUFFIXES = {".py", ".sql", ".txt", ".toml"}


def dataset_fingerprint(cases: list[dict]) -> str:
    payload = json.dumps(cases, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def implementation_paths(root: Path | None = None) -> list[Path]:
    """Files covered by the implementation fingerprint. Secrets are not included."""
    base = ROOT if root is None else Path(root)
    paths: list[Path] = []
    for folder, suffixes in (
        (base / "backend" / "app", {".py"}),
        (base / "backend" / "migrations", {".sql"}),
        (base / "sdk" / "src", {".py"}),
        (base / "benchmark", {".py"}),
    ):
        if not folder.is_dir():
            continue
        for path in sorted(folder.rglob("*")):
            if not path.is_file() or path.suffix not in suffixes:
                continue
            if any(part in {".venv", "site-packages", "__pycache__"} for part in path.parts):
                continue
            paths.append(path)
    for name in ("backend/requirements.txt", "sdk/pyproject.toml", "benchmark/requirements.txt"):
        paths.append(base / name)
    return paths


def implementation_fingerprint(root: Path | None = None) -> str:
    """Hash the backend, SDK, migrations, manifests, and benchmark sources."""
    base = ROOT if root is None else Path(root)
    return _hash_files(implementation_paths(base), base)


def frontend_fingerprint(root: Path | None = None) -> str:
    """Hash the dashboard source. This is not the API implementation hash."""
    base = ROOT if root is None else Path(root)
    folder = base / "frontend" / "src"
    paths = [path for path in sorted(folder.rglob("*")) if path.is_file() and path.suffix in {".js", ".jsx", ".css"}]
    return _hash_files(paths, base)


def _hash_files(paths: list[Path], base: Path | None = None) -> str:
    anchor = ROOT if base is None else base
    digest = hashlib.sha256()
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(path.name)
        digest.update(path.relative_to(anchor).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()
