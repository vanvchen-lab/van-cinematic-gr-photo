"""Run independent test processes with explicit optional coverage."""

import argparse
import subprocess
import sys
from pathlib import Path


def main():
    if not __debug__:
        raise SystemExit("optimized Python disables assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", type=Path)
    parser.add_argument("--fixtures", type=Path)
    parser.add_argument("--venv-python", type=Path)
    options = parser.parse_args()
    if options.fixtures and not options.venv_python:
        parser.error("fixtures require --venv-python")
    extra = [options.batch] if options.batch else []
    base = sys.executable
    venv = options.venv_python
    suites = [
        ("base", base, "test_cinematic_frame", []),
        ("revision", base, "test_revision", []),
        ("audit", base, "test_audit", extra),
        ("fallback", base, "test_vision", []),
        (
            "models",
            venv if options.fixtures else None,
            "test_vision",
            [options.fixtures],
        ),
        ("colour+registration", venv, "accept_colour", []),
    ]
    summary = {"real batch": "requested" if extra else "SKIP"}
    for name, python, script, args in suites:
        if not python:
            summary[name] = "SKIP"
            continue
        status = subprocess.run(
            [python, "-B", Path(__file__).with_name(script + ".py"), *args]
        )
        summary[name] = "FAIL" if status.returncode else "PASS"
    print(summary)
    return int("FAIL" in summary.values())


if __name__ == "__main__":
    raise SystemExit(main())
