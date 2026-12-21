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
    parser.add_argument("--strict-batch", action="store_true")
    options = parser.parse_args()
    if options.fixtures and not options.venv_python:
        parser.error("fixtures require --venv-python")
    extra = [options.batch] if options.batch else []
    if options.strict_batch:
        if not extra:
            parser.error("--strict-batch requires --batch")
        extra.append("--strict-batch")
    base = sys.executable
    venv = options.venv_python
    suites = [
        ("protection", base, "test_protection", []),
        ("aesthetics", base, "test_aesthetics", []),
        ("emulsion", base, "test_emulsion", []),
        ("optics", base, "test_optics", []),
        ("expansion", base, "test_expansion", []),
        ("inspection", base, "test_inspection", []),
        ("decision", base, "test_decision", []),
        ("drift",base,"test_drift",[]),
        ("direction",base,"test_direction",[]),
        ("check",base,"test_check",[]),
        ("landmarks",base,"test_landmarks",[]),
        ("structure",base,"test_structure",[]),
        ("subjects",base,"test_subjects",[]),
        ("studio",base,"test_studio",[]),
        ("strength",base,"test_strength",[]),
        ("refinement",base,"test_refinement",[]),
        ("matte",base,"test_matte",[]),
        ("trimap",base,"test_trimap",[]),
        ("harmony",base,"test_harmony",[]),
        ("selective", base, "test_selective", []),
        ("finish", base, "test_finish", []),
        ("palette", base, "test_palette", []),
        ("print", base, "test_print", []),
        ("rules", base, "test_rules", []),
        ("composition", base, "test_composition", []),
        ("gate", base, "test_gate", []),
        ("brands", base, "test_brands", []),
        ("rendering", base, "test_rendering", []),
        ("ricoh", base, "test_ricoh", []),
        ("gh2", base, "test_gh2", []),
        ("base", base, "test_cinematic_frame", []),
        ("revision", base, "test_revision", []),
        ("fifth", base, "test_fifth", []),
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
    summary = {"real batch": "INCOMPLETE" if extra else "SKIP"}
    for name, python, script, args in suites:
        if not python:
            summary[name] = "SKIP"
            continue
        status = subprocess.run(
            [python, "-B", Path(__file__).with_name(script + ".py"), *args],
            stdout=subprocess.PIPE if name == "audit" and extra else None, text=True
        )
        summary[name] = "FAIL" if status.returncode else "PASS"
        if status.stdout is not None:
            print(status.stdout, end="")
            for line in status.stdout.splitlines():
                if line.startswith("REAL_BATCH "):
                    summary["real batch"] = line.removeprefix("REAL_BATCH ")
                    summary[name] = "FAIL" if status.returncode else line.split()[1]
    print(summary)
    return int("FAIL" in summary.values() or "INCOMPLETE" in summary.values())


if __name__ == "__main__":
    raise SystemExit(main())
