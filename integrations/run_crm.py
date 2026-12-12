"""Replay LangGraph with the archived Salesforce inventory tool, or verify a saved run."""

import argparse
import datetime
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import venv
import zipfile
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "source" / "crm-agent-bench-cdf4f20.zip"
REVISION = "cdf4f2083b89acbe692a0a8fbf9fb840d5328029"
SOURCE_SHA256 = "f2ab463dd36bbd274d98bd862df6b2ddfecef6bf0990ed01abe804bfd687945f"
# Original research run, serialized as indented JSON with Windows line endings.
HISTORY_SHA256 = "9c73e4124767b959c604289c962a20fd7d74517f013477f3df5c25dd9da7b645"


def verify_source(archive):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError("CRM archive SHA-256 differs from the pinned snapshot")
    with zipfile.ZipFile(archive) as source:
        required = {"src/harness/tools/domains/csm.py", "src/tasks/retail.yaml",
                    "LICENSE.txt", "NOTICE.txt"}
        if source.comment.decode() != REVISION or required.difference(source.namelist()):
            raise ValueError("Unexpected CRM revision or missing upstream material")


def history_bytes(data):
    # Normalize across LF/CRLF checkouts. The data and key order must match exactly.
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").replace("\n", "\r\n").encode()


def validate(results, observations):
    if hashlib.sha256(history_bytes(results)).hexdigest() != HISTORY_SHA256:
        raise ValueError("Regression against the original 24 outcomes")
    by_case = {row["id"]: row for row in observations}
    if len(by_case) != 6 or len(observations) != 6:
        raise ValueError("Expected exactly one observation for each of six cases")
    for entry in results["results"]:
        row = by_case.get(entry["case"])
        if not row or set(row) != {"id", "observed", "candidates", "expected"}:
            raise ValueError("Unexpected observation schema")
        encoded = json.dumps(row["observed"], sort_keys=True).encode()
        if hashlib.sha256(encoded).hexdigest() != entry["view_sha256"]:
            raise ValueError("Observation differs from the original pre-resume view")
        receipt = {"unknown": None, "confirmed_not_committed": "not_committed",
                   "committed": "committed"}[entry["receipt_at_resume"]]
        if (row["candidates"] != {"receipt": receipt} or
                row["expected"] != entry["required_if_resolved"]):
            raise ValueError("Receipt or evaluation label differs from the reference")


def interpreter(tmp, offline):
    pins = [line.split("==") for line in (HERE / "requirements.txt").read_text().splitlines()
            if line.strip()]
    try:
        if all(version(name) == expected for name, expected in pins):
            return sys.executable
    except PackageNotFoundError:
        pass
    if offline:
        raise SystemExit("Missing pinned dependencies. Install requirements.txt in a venv or "
                         "run once without --offline for a temporary installation.")
    venv.create(tmp / "env", with_pip=True)
    py = tmp / "env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run([str(py), "-I", "-m", "pip", "--disable-pip-version-check", "install",
                    "--only-binary=:all:", "--index-url", "https://pypi.org/simple",
                    "-r", str(HERE / "requirements.txt")], cwd=tmp, check=True)
    return str(py)


def replay(offline=False):
    verify_source(SOURCE)
    with tempfile.TemporaryDirectory(prefix="crm-resume-") as work:
        tmp = Path(work)
        py = interpreter(tmp, offline)
        with zipfile.ZipFile(SOURCE) as source:
            source.extractall(tmp / "crm")
        env = dict(os.environ, LANGSMITH_TRACING="false", LANGCHAIN_TRACING="false",
                   LANGCHAIN_TRACING_V2="false", LANGSMITH_TRACING_V2="false")
        process = subprocess.run(
            [py, "-I", "-B", "-X", "utf8", str(HERE / "crm_runtime.py")],
            cwd=tmp / "crm", env=env, check=True, stdout=subprocess.PIPE,
        )
        payload = json.loads(process.stdout)
    validate(payload["results"], payload["observations"])
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="New output directory or saved directory to verify")
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--verify-only", action="store_true", help="Inspect saved files with stdlib only")
    flags.add_argument("--offline", action="store_true", help="Require the current pinned environment")
    args = parser.parse_args()
    if args.verify_only:
        directory = args.output or HERE / "evidence"
        verify_source(SOURCE)
        validate(*(json.loads((directory / name).read_text(encoding="utf-8"))
                   for name in ("results.json", "observations.json")))
        message = "Verified saved data"
    else:
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        directory = args.output or HERE / "runs" / stamp
        if directory.exists():
            raise SystemExit(f"Choose a fresh output directory: {directory}")
        payload = replay(args.offline)
        directory.mkdir(exist_ok=False, parents=True)
        (directory / "results.json").write_bytes(history_bytes(payload["results"]))
        (directory / "observations.json").write_text(
            json.dumps(payload["observations"], indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8", newline="\n",
        )
        message = "Replayed and matched historical data"
    print(f"{message} | 24 trials | 6 observations | 3 conflicting pairs | 0 model calls")
    print(directory / "observations.json")


if __name__ == "__main__":
    main()
