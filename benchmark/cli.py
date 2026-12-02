"""Command-line entry point. Isolation is applied before the application is imported."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    """Run the benchmark, or compare two existing reports."""
    parser = argparse.ArgumentParser(description="Run the AgentShield security benchmark.")
    parser.add_argument("--output", default="benchmark/results", help="Directory for the JSON and Markdown reports.")
    parser.add_argument("--postgres", action="store_true", help="Run the local PostgreSQL concurrency scenarios.")
    parser.add_argument("--combined", action="store_true", help="Run SQLite and PostgreSQL, then write one combined report.")
    parser.add_argument(
        "--compare",
        nargs=2,
        metavar=("FIRST", "SECOND"),
        help="Compare two reports for equivalent security outcomes.",
    )
    parser.add_argument("--performance", action="store_true", help="Measure SQLite performance workloads.")
    parser.add_argument("--performance-postgres", action="store_true", help="Measure local PostgreSQL performance workloads.")
    parser.add_argument("--performance-primary", action="store_true", help="Repeat SQLite performance at concurrency 1.")
    parser.add_argument(
        "--performance-postgres-primary",
        action="store_true",
        help="Repeat local PostgreSQL performance at concurrency 1.",
    )
    parser.add_argument("--performance-allow-payment", action="store_true", help="Measure SQLite ALLOW payment execution only.")
    parser.add_argument(
        "--performance-allow-payment-postgres",
        action="store_true",
        help="Measure local PostgreSQL ALLOW payment execution only.",
    )
    parser.add_argument(
        "--assemble-final",
        nargs=3,
        metavar=("SECURITY", "SQLITE_PERFORMANCE", "POSTGRES_PERFORMANCE"),
        help="Assemble one final report from three compatible component reports.",
    )
    parser.add_argument(
        "--assemble-multi-run",
        nargs=5,
        metavar=("SECURITY", "SQLITE_PERFORMANCE", "POSTGRES_PERFORMANCE", "SQLITE_ALLOW", "POSTGRES_ALLOW"),
        help="Assemble historical official measurements with the later ALLOW-payment component.",
    )
    parser.add_argument(
        "--export-frontend",
        metavar="FINAL_JSON",
        help="Write a static frontend snapshot and judge summary from a final report.",
    )
    args = parser.parse_args(argv)
    selected = [
        args.postgres,
        args.combined,
        args.performance,
        args.performance_postgres,
        args.performance_primary,
        args.performance_postgres_primary,
        args.performance_allow_payment,
        args.performance_allow_payment_postgres,
        bool(args.assemble_final),
        bool(args.assemble_multi_run),
        bool(args.export_frontend),
        bool(args.compare),
    ]
    if sum(bool(item) for item in selected) > 1:
        print("choose one benchmark command")
        return 1
    if args.compare:
        return _compare(args.compare[0], args.compare[1])
    if args.combined:
        return _combined(args.output)
    if args.postgres:
        from benchmark.isolation import apply_postgres

        state = apply_postgres()
        from benchmark.postgres_runner import run

        return run(state, args.output)
    if args.performance or args.performance_primary:
        return _performance(args.output, postgres=False, primary=args.performance_primary)
    if args.performance_postgres or args.performance_postgres_primary:
        return _performance(args.output, postgres=True, primary=args.performance_postgres_primary)
    if args.performance_allow_payment or args.performance_allow_payment_postgres:
        return _allow_payment(args.output, postgres=args.performance_allow_payment_postgres)
    if args.assemble_final:
        return _assemble(args.assemble_final, args.output)
    if args.assemble_multi_run:
        return _assemble_multi_run(args.assemble_multi_run, args.output)
    if args.export_frontend:
        return _export_frontend(args.export_frontend)
    from benchmark.isolation import apply

    state = apply()
    from benchmark.runner import run

    return run(state, args.output)


def _performance(output: str, *, postgres: bool, primary: bool) -> int:
    if postgres:
        from benchmark.isolation import apply_postgres

        state = apply_postgres()
    else:
        from benchmark.isolation import apply

        state = apply()
    from benchmark.performance import run

    return run(state, output, primary_only=primary)


def _allow_payment(output: str, *, postgres: bool) -> int:
    if postgres:
        from benchmark.isolation import apply_postgres

        state = apply_postgres()
    else:
        from benchmark.isolation import apply

        state = apply()
    from benchmark.performance import run_allow_payment

    return run_allow_payment(state, output)


def _assemble_multi_run(paths: list[str], output: str) -> int:
    from benchmark.final_report import AssembleError, assemble_multi_run, load_report

    try:
        return assemble_multi_run(*(load_report(path) for path in paths), output)
    except AssembleError as exc:
        print(f"assemble={exc.code}")
        return 1


def _assemble(paths: list[str], output: str) -> int:
    from benchmark.final_report import AssembleError, assemble, load_report

    try:
        return assemble(load_report(paths[0]), load_report(paths[1]), load_report(paths[2]), output)
    except AssembleError as exc:
        print(f"assemble={exc.code}")
        return 1


def _export_frontend(final_path: str) -> int:
    from benchmark.final_report import load_report
    from benchmark.snapshot import hackathon_summary, write_snapshot

    root = Path(__file__).resolve().parents[1]
    final = load_report(final_path)
    snapshot_path = write_snapshot(final, root / "docs" / "benchmark-frontend-snapshot.example.json")
    summary_path = root / "docs" / "benchmark-hackathon-summary.md"
    summary_path.write_text(hackathon_summary(final), encoding="utf-8")
    print(f"snapshot={snapshot_path}")
    print(f"summary={summary_path}")
    print("static_snapshot=true")
    return 0


def _combined(output: str) -> int:
    root = Path(__file__).resolve().parents[1]
    sqlite_code, sqlite_path = _child(root, ["--output", output], include_postgres_url=False)
    postgres_code, postgres_path = _child(root, ["--postgres", "--output", output], include_postgres_url=True)
    if sqlite_path is None or postgres_path is None:
        print("combined=incomplete")
        return 1
    from benchmark.combine import CombineError, combine

    try:
        code = combine(
            json.loads(sqlite_path.read_text(encoding="utf-8")),
            json.loads(postgres_path.read_text(encoding="utf-8")),
            output,
        )
    except CombineError as exc:
        print(f"combined={exc.code}")
        return 1
    if sqlite_code or postgres_code or code:
        return 1
    return 0


def _child(root: Path, args: list[str], *, include_postgres_url: bool) -> tuple[int, Path | None]:
    env = os.environ.copy()
    if not include_postgres_url:
        env.pop("BENCHMARK_POSTGRES_URL", None)
        env.pop("TEST_DATABASE_URL", None)
    completed = subprocess.run(
        [sys.executable, "-m", "benchmark", *args],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
    )
    json_path = None
    for line in completed.stdout.splitlines():
        if line.startswith("json="):
            json_path = Path(line.removeprefix("json="))
        elif "://" not in line:
            print(line)
    for line in completed.stderr.splitlines():
        if "://" not in line and "password" not in line.lower():
            print(line)
    return completed.returncode, json_path


def _compare(first: str, second: str) -> int:
    from benchmark.report import compare_runs

    left = json.loads(Path(first).read_text(encoding="utf-8"))
    right = json.loads(Path(second).read_text(encoding="utf-8"))
    result = compare_runs(left, right)
    destination = Path(second).resolve().parent / "reproducibility.json"
    destination.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"equivalent={str(result['equivalent_security_outcomes']).lower()}")
    print(f"report={destination}")
    return 0 if result["equivalent_security_outcomes"] else 1
