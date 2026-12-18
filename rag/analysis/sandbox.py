"""Running a recipe in the sandbox: a separate, locked-down Python process (spec section 6.3).

The serving process never runs analysis code itself. `Sandbox.run` starts rag/analysis/worker.py
with an isolated interpreter (-I: no user site, no PYTHON* variables, not the current folder), an
environment holding no keys, a working folder outside the repository, and its limits: wall-clock
time (enforced here, by killing it), CPU time and memory (enforced on itself, by the operating
system, before it imports anything), no child processes, and an audit hook that refuses network
access and file writes, and reads outside the code and the release's panels.

Results are kept in memory only, for this process (a small cache: a recipe on an immutable release
always gives the same answer), never written to disk, the corpus or the claims registry.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from .recipes import RECIPES, RecipeError, check_params

log = logging.getLogger(__name__)

WORKER = Path(__file__).with_name("worker.py")
TIMEOUT_S = 120
MEMORY_MB = 3072
MAX_RUNNING = 2                       # runs at once, per server
MAX_OUTPUT = 8 * 1024 * 1024
CACHE_SIZE = 32
# what the worker may see of the environment: enough for Python and the OS to start, nothing else
PASSED_ENV = ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "LANG", "LC_ALL")


class SandboxError(RuntimeError):
    """The run failed for a reason the model cannot fix by changing parameters (timeout, crash). The
    message may be shown to the model, so it never carries the process's own output (local paths)."""


@dataclass(frozen=True)
class Run:
    recipe: str
    params: dict
    values: dict
    table: dict | None
    chart: dict | None
    notes: list
    sample: dict
    png: bytes | None
    ms: int


class Sandbox:
    def __init__(self, panels_dir: Path, timeout_s: float = TIMEOUT_S, memory_mb: int = MEMORY_MB,
                 max_running: int = MAX_RUNNING, work_dir: Path | None = None):
        self.panels_dir = Path(panels_dir).resolve()
        self.timeout_s, self.memory_mb = timeout_s, memory_mb
        self._slots = threading.BoundedSemaphore(max_running)
        self._cache: OrderedDict[str, Run] = OrderedDict()
        self._lock = threading.Lock()
        self.work_dir = Path(work_dir or tempfile.gettempdir()) / "rag-sandbox"
        self.work_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ the process
    def _env(self) -> dict:
        env = {k: os.environ[k] for k in PASSED_ENV if k in os.environ}
        env.update(MPLBACKEND="Agg", PYTHONHASHSEED="0", PYTHONIOENCODING="utf-8",
                   OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", NUMEXPR_NUM_THREADS="1",
                   MPLCONFIGDIR=str(self.work_dir / "matplotlib"))
        return env

    def _call(self, request: dict) -> dict:
        request = {**request, "panels": str(self.panels_dir), "memory_mb": self.memory_mb,
                   "cpu_s": int(self.timeout_s) + 5}
        if not self._slots.acquire(timeout=self.timeout_s):
            raise SandboxError("the analysis sandbox is busy; try again in a minute")
        try:
            proc = subprocess.Popen([sys.executable, "-I", str(WORKER)], stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self._env(),
                                    cwd=self.work_dir, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                out, err = proc.communicate(json.dumps(request).encode("utf-8") + b"\n", timeout=self.timeout_s)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise SandboxError(f"the analysis took longer than {self.timeout_s:.0f} s and was stopped")
        finally:
            self._slots.release()
        if len(out) > MAX_OUTPUT:
            raise SandboxError("the analysis returned too much output")
        try:
            reply = json.loads(out.decode("utf-8").strip().splitlines()[-1])
        except (ValueError, IndexError):
            reply = None
        if not isinstance(reply, dict):
            detail = err.decode("utf-8", "replace").strip().splitlines()[-1:] or ["no output"]
            log.error("analysis sandbox exited with %s: %s", proc.returncode, detail[0][:500])
            raise SandboxError(f"the analysis process stopped unexpectedly (exit code {proc.returncode}), "
                               "possibly at its memory limit")
        reply["exit_code"] = proc.returncode
        return reply

    def probe(self, name: str, target: str | None = None) -> dict:
        """Try one forbidden thing inside the sandbox (tests and `python -m rag doctor`)."""
        try:
            return self._call({"probe": name, "target": target})
        except SandboxError as e:
            return {"blocked": True, "error": str(e)}

    # ------------------------------------------------------------ recipes
    def run(self, recipe: str, params: dict) -> Run:
        if recipe not in RECIPES:
            raise RecipeError(f"unknown recipe {recipe!r}; recipes are {sorted(RECIPES)}")
        used = check_params(RECIPES[recipe], params)       # fail fast, before starting a process
        key = json.dumps([recipe, used], sort_keys=True)
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        reply = self._call({"recipe": recipe, "params": used})
        if not reply.get("ok"):
            if reply.get("kind") == "recipe":
                raise RecipeError(reply["error"])
            raise SandboxError(f"the analysis failed ({reply.get('error', 'unknown error')})")
        run = Run(recipe, reply["params"], reply["values"], reply["table"], reply["chart"], reply["notes"],
                  reply.get("sample") or {}, base64.b64decode(reply["png"]) if reply.get("png") else None,
                  reply["ms"])
        with self._lock:
            self._cache[key] = run
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
        return run
