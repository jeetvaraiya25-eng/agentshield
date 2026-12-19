"""Regression tests for the versioned source fingerprints."""

import shutil
from pathlib import Path

from benchmark.provenance import (
    FRONTEND_FINGERPRINT_VERSION,
    ROOT,
    frontend_fingerprint,
    frontend_paths,
    metrics_fingerprint,
    metrics_paths,
)
from benchmark.runner import _fingerprint


def _copy_frontend(destination: Path) -> None:
    for path in frontend_paths(ROOT):
        target = destination / path.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def test_frontend_fingerprint_version_is_explicit():
    assert FRONTEND_FINGERPRINT_VERSION == "frontend-fingerprint-2"
    covered = {path.relative_to(ROOT).as_posix() for path in frontend_paths(ROOT)}
    assert "frontend/src/data/v2-evaluation.json" in covered
    assert "frontend/src/app/evaluation.jsx" in covered
    assert "frontend/server/proxy.mjs" in covered
    assert "frontend/package-lock.json" in covered
    assert "frontend/public/evidence/manifest.json" in covered
    assert all("node_modules" not in item and "/dist/" not in item for item in covered)


def test_changing_evaluation_json_changes_the_frontend_fingerprint(tmp_path):
    _copy_frontend(tmp_path)
    before = frontend_fingerprint(tmp_path)
    target = tmp_path / "frontend" / "src" / "data" / "v2-evaluation.json"
    target.write_text(target.read_text() + "\n")
    assert frontend_fingerprint(tmp_path) != before


def test_changing_application_source_changes_the_frontend_fingerprint(tmp_path):
    _copy_frontend(tmp_path)
    before = frontend_fingerprint(tmp_path)
    target = tmp_path / "frontend" / "src" / "app" / "evaluation.jsx"
    target.write_text(target.read_text() + "\n")
    assert frontend_fingerprint(tmp_path) != before


def test_changing_proxy_code_changes_the_frontend_fingerprint(tmp_path):
    _copy_frontend(tmp_path)
    before = frontend_fingerprint(tmp_path)
    target = tmp_path / "frontend" / "server" / "proxy.mjs"
    target.write_text(target.read_text() + "\n")
    assert frontend_fingerprint(tmp_path) != before


def test_generated_files_and_installed_dependencies_do_not_change_the_frontend_fingerprint(tmp_path):
    _copy_frontend(tmp_path)
    before = frontend_fingerprint(tmp_path)
    generated = tmp_path / "frontend" / "dist" / "assets" / "app.js"
    generated.parent.mkdir(parents=True)
    generated.write_text("generated\n")
    dependency = tmp_path / "frontend" / "node_modules" / "leftpad" / "index.js"
    dependency.parent.mkdir(parents=True)
    dependency.write_text("module.exports = 1\n")
    cache = tmp_path / "frontend" / "node_modules" / ".vite" / "deps.js"
    cache.parent.mkdir(parents=True)
    cache.write_text("cache\n")
    assert frontend_fingerprint(tmp_path) == before


def test_identical_frontend_snapshots_match(tmp_path):
    left = tmp_path / "left"
    right = tmp_path / "right"
    _copy_frontend(left)
    _copy_frontend(right)
    assert frontend_fingerprint(left) == frontend_fingerprint(right) == frontend_fingerprint(ROOT)


def _copy_metrics(destination: Path) -> None:
    source = ROOT / "benchmark"
    for path in metrics_paths(source):
        target = destination / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def test_metrics_fingerprint_ignores_environment_caches_results_and_archives(tmp_path):
    _copy_metrics(tmp_path)
    before = metrics_fingerprint(tmp_path)
    for relative, body in (
        (".venv/lib/site-packages/pkg.py", "value = 1\n"),
        ("site-packages/other.py", "value = 2\n"),
        ("__pycache__/runner.cpython-314.pyc", "cache"),
        ("results/report.json", "{\"generated\": true}\n"),
    ):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    archive = tmp_path.parent / "private-investigation" / "notes.py"
    archive.parent.mkdir()
    archive.write_text("private = True\n")
    assert metrics_fingerprint(tmp_path) == before
    other = tmp_path / "elsewhere" / "benchmark"
    _copy_metrics(other)
    assert metrics_fingerprint(other) == metrics_fingerprint(ROOT / "benchmark")
    assert _fingerprint() == metrics_fingerprint(ROOT / "benchmark")


def test_changing_benchmark_source_changes_the_metrics_fingerprint(tmp_path):
    _copy_metrics(tmp_path)
    before = metrics_fingerprint(tmp_path)
    target = tmp_path / "runner.py"
    target.write_text(target.read_text() + "\n")
    assert metrics_fingerprint(tmp_path) != before
