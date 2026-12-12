"""Explicit opt-in CLI bridges. No account files, transcripts or credentials are read."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .runtimes import canonical, live_codex, validate_keys

SENDER = "claude-sonnet-5-5-low"
RECEIVERS = ("gpt-6.3-astra", "deepseek-v4.1-flash")
PROVIDERS = {SENDER: "agy", RECEIVERS[0]: "codex exec", RECEIVERS[1]: "CodeBuddy Code"}


def executable(name):
    manual = os.environ.get("FIELD_" + name.upper())
    path = manual or shutil.which(name)
    if not path:
        raise RuntimeError(f"Set FIELD_{name.upper()} to the installed {name} executable")
    return str(Path(path).resolve())


def parse(text):
    """Allow Markdown wrapping around one answer object. Never retain other text."""
    if isinstance(text, dict):
        return text
    if not isinstance(text, str):
        raise ValueError("No answer object")
    def unique(items):
        if len(dict(items)) != len(items):
            raise ValueError("Duplicate key")
        return dict(items)
    return json.loads(text[text.index("{"):text.rindex("}") + 1], object_pairs_hook=unique)


def schema(keys):
    return {"type": "object", "properties": {k: {"type": "string"} for k in keys},
            "required": list(keys), "additionalProperties": False}


def request(model, prompt, keys):
    if model == RECEIVERS[0]:
        return live_codex(prompt, list(keys), model)
    with tempfile.TemporaryDirectory(prefix="field-run-") as td:
        if model == SENDER:
            Path(td, "shape.json").write_text(canonical(schema(keys)), encoding="utf-8")
            cmd = [executable("agy"), "--model", model, "--disable-slash-commands",
                   "--output-format", "json", "--json-schema", "shape.json",
                   "--print-timeout", "130s", "--print", prompt]
            stdin = b""
        elif model == RECEIVERS[1]:
            program = executable("codebuddy")
            # On Windows npm shims pass an empty --tools value through cmd unreliably.
            if program.lower().endswith(".cmd"):
                program = str(Path(program).parent / "node_modules/@tencent-ai/codebuddy-code/bin/codebuddy")
            cmd = (["node", program] if Path(program).suffix in (".js", ".cjs") or
                   (os.name == "nt" and not program.endswith(".exe")) else [program])
            cmd += ["-p", "--model", model, "--tools", "", "--strict-mcp-config",
                    "--no-session-persistence", "--max-turns", "1", "--output-format", "json"]
            stdin = prompt.encode()
        else:
            raise ValueError("Unknown model")
        t = time.monotonic()
        run = subprocess.run(cmd, cwd=td, input=stdin, capture_output=True, timeout=160,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        seconds = round(time.monotonic() - t, 3)
        if run.returncode:
            raise RuntimeError(f"{PROVIDERS[model]} exited with {run.returncode}")
        reply = json.loads(run.stdout)
        if isinstance(reply, list):
            if not reply or any(v.get("type") not in ("message", "reasoning", "result") for v in reply):
                raise RuntimeError("Unexpected CLI event")
            reply = reply[-1]
        if model == SENDER:
            if reply.get("status") != "SUCCESS":
                raise RuntimeError("Sender did not complete")
            answer = reply.get("response")
        else:
            if reply.get("is_error") or reply.get("subtype") != "success":
                raise RuntimeError("Receiver did not complete")
            answer = reply.get("result")
        parsed = validate_keys(parse(answer), keys)
        return parsed, {"provider": PROVIDERS[model], "model": model, "status": "completed", "seconds": seconds,
                        "usage": {k: v for k,v in (reply.get("usage") or {}).items()
                                  if isinstance(v, int) and "token" in k.lower()}}
