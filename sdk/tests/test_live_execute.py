"""Launch the live SDK harness in a process that is allowed to open a local socket."""

import json
import os
import subprocess
import sys
from pathlib import Path


def test_live_http_sdk_does_not_retry_execution() -> None:
    env = os.environ.copy()
    root = Path(__file__).resolve().parents[2]
    env["PYTHONPATH"] = os.pathsep.join([str(root / "backend"), str(root / "sdk" / "src"), env.get("PYTHONPATH", "")])
    env["GEMINI_ENABLED"] = "false"
    env["SUPABASE_URL"] = ""
    env["SUPABASE_KEY"] = ""
    completed = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("live_execute_harness.py"))],
        cwd=root,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    report = json.loads(completed.stdout)
    uncertain, lost = report["results"]
    assert uncertain == {
        "scenario": "uncertain_503",
        "sdk_error": "UnknownOutcome",
        "status_code": 503,
        "execute_posts_for_first_call": 1,
        "execute_posts_total": 2,
        "status_after": "unknown",
        "repeat_error": "ExecutionConflict",
        "simulator_calls": 1,
    }
    assert lost["scenario"] == "lost_response"
    assert lost["sdk_error"] == "UncertainExecution"
    assert lost["repeat_error"] == "ExecutionConflict"
    assert lost["status_after"] == "succeeded"
    assert lost["simulator_calls"] == 1
    assert lost["execute_posts"] == 2
