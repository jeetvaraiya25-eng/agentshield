"""Fingerprints for new evaluation runs.

`dataset_fingerprint` hashes a declared case list. It does not identify the
application. `implementation_fingerprint` hashes the application, SDK, SQL
migrations, dependency manifests, and benchmark sources that are present in
this working tree. It does not hash secrets, virtual environments, site-packages,
caches, generated reports, pitch decks, or videos. A Git commit by itself does
not cover uncommitted files.

`frontend_fingerprint` is version `frontend-fingerprint-2`. Version 1 hashed
only `frontend/src` JavaScript and CSS, so a change to the evaluation JSON did
not change the hash. Version 2 also hashes evaluation data, static assets,
public evidence manifests, dependency manifests, the lockfile, build
configuration, and the API proxy. Historical reports keep the hash they
recorded. This function does not recompute or relabel those earlier hashes.

The metrics fingerprint is version `metrics-fingerprint-2`. It hashes benchmark
Python sources relative to the benchmark directory. It skips tests, caches,
virtual environments, site-packages, generated results, and private archives.
Absolute checkout paths are not part of the hash.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_TEXT_SUFFIXES = {".py", ".sql", ".txt", ".toml"}
FRONTEND_FINGERPRINT_VERSION = "frontend-fingerprint-2"
METRICS_FINGERPRINT_VERSION = "metrics-fingerprint-2"
_SKIP_PARTS = {
    ".venv",
    "site-packages",
    "__pycache__",
    "node_modules",
    "dist",
    ".vite",
    "coverage",
    ".pytest_cache",
}
_FRONTEND_SUFFIXES = {
    ".js",
    ".jsx",
    ".css",
    ".json",
    ".html",
    ".mjs",
    ".txt",
    ".svg",
    ".png",
    ".webp",
    ".woff2",
}
_FRONTEND_FILES = (
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/vite.config.js",
    "frontend/vercel.json",
    "frontend/index.html",
    "frontend/api/index.js",
)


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


def frontend_paths(root: Path | None = None) -> list[Path]:
    """Files covered by frontend-fingerprint-2. Secrets and generated output are excluded."""
    base = ROOT if root is None else Path(root)
    paths: list[Path] = []
    for folder in (
        base / "frontend" / "src",
        base / "frontend" / "public",
        base / "frontend" / "server",
        base / "frontend" / "api",
    ):
        if not folder.is_dir():
            continue
        for path in sorted(folder.rglob("*")):
            if not path.is_file() or path.suffix not in _FRONTEND_SUFFIXES:
                continue
            if any(part in _SKIP_PARTS for part in path.parts):
                continue
            if path.name.startswith(".env"):
                continue
            paths.append(path)
    for name in _FRONTEND_FILES:
        path = base / name
        if path.is_file():
            paths.append(path)
    unique = []
    seen: set[Path] = set()
    for path in paths:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(path)
    return sorted(unique, key=lambda item: item.relative_to(base).as_posix())


def frontend_fingerprint(root: Path | None = None) -> str:
    """Hash the dashboard sources covered by frontend-fingerprint-2."""
    base = ROOT if root is None else Path(root)
    digest = hashlib.sha256()
    digest.update(FRONTEND_FINGERPRINT_VERSION.encode())
    digest.update(b"\0")
    for path in frontend_paths(base):
        if not path.is_file():
            raise FileNotFoundError(path.name)
        digest.update(path.relative_to(base).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def metrics_paths(benchmark_dir: Path | None = None) -> list[Path]:
    """Benchmark Python sources covered by metrics-fingerprint-2."""
    root = Path(__file__).resolve().parent if benchmark_dir is None else Path(benchmark_dir)
    paths = []
    for path in sorted(root.rglob("*.py")):
        if any(part in {"tests", "__pycache__", ".venv", "site-packages", "results"} for part in path.parts):
            continue
        paths.append(path)
    return paths


def metrics_fingerprint(benchmark_dir: Path | None = None) -> str:
    """Hash benchmark sources. The digest does not include the checkout path."""
    root = Path(__file__).resolve().parent if benchmark_dir is None else Path(benchmark_dir)
    hasher = hashlib.sha256()
    for path in metrics_paths(root):
        hasher.update(path.relative_to(root).as_posix().encode())
        hasher.update(path.read_bytes())
    return hasher.hexdigest()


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
