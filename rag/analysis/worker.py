"""The sandboxed side of a re-analysis run. Started by rag/analysis/sandbox.py as

    python -I worker.py            (request on stdin, one JSON line of output on stdout)

and never imported by the serving process. In order:
  1. limit itself: memory, CPU time, no child processes (a Windows job object; rlimits on Linux,
     where, once the imports are done, the kernel also refuses to write any file);
  2. import everything a recipe needs (numpy, pandas, scipy, powerlaw, matplotlib, thiel_common);
  3. install an audit hook that cannot be removed, which from then on refuses network access,
     starting processes, loading native libraries, writing, deleting or renaming files, and reading
     any file outside the Python installation, rag/, thiel_common.py and the release's panels;
  4. run one recipe on the panels and print the result.
The parent passes no API keys or other secrets in the environment, and #10 runs it in a container
without a network. Probes (`{"probe": ...}`) try each forbidden thing; tests and `python -m rag
doctor` use them to show the sandbox refuses it.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class Blocked(PermissionError):
    pass


def limit_self(memory_mb: int, cpu_s: int) -> None:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class EXTENDED(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", ctypes.c_ulonglong * 6),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        job = k32.CreateJobObjectW(None, None)
        info = EXTENDED()
        # process memory, user CPU time, at most one process (no children), killed with the job
        info.BasicLimitInformation.LimitFlags = 0x100 | 0x2 | 0x8 | 0x2000
        info.BasicLimitInformation.PerProcessUserTimeLimit = cpu_s * 10_000_000
        info.BasicLimitInformation.ActiveProcessLimit = 1
        info.ProcessMemoryLimit = memory_mb * 1024 * 1024
        if not (job and k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
                and k32.AssignProcessToJobObject(job, k32.GetCurrentProcess())):
            raise OSError(f"could not apply the sandbox limits (Windows error {ctypes.get_last_error()})")
        limit_self.job = job                              # the handle must stay open for the limits to hold
    else:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (memory_mb * 1024 * 1024,) * 2)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s + 1))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def forbid_writes() -> None:
    """Linux: from now on the kernel refuses to grow any file (set after the imports, which may write
    matplotlib's font cache). Pipes are not files, so the result still reaches the parent."""
    if sys.platform != "win32":
        import resource
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))


FORBIDDEN_EVENTS = ("socket.", "subprocess.", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.fork",
                    "os.forkpty", "os.startfile", "os.kill", "os.remove", "os.unlink", "os.rename", "os.rmdir",
                    "os.mkdir", "os.chmod", "os.chown", "os.link", "os.symlink", "os.truncate", "os.utime",
                    "shutil.", "ctypes.dlopen", "ctypes.dlsym", "ctypes.call_function", "winreg.", "_winapi.",
                    "urllib.", "http.", "ftplib.", "smtplib.", "webbrowser.", "sqlite3.connect", "pty.")
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC


def install_guard(readable: list[Path]) -> None:
    roots = [os.path.normcase(os.path.realpath(p)) for p in readable]

    def allowed(path) -> bool:
        if isinstance(path, int):
            return True                                   # an already-open descriptor (stdin, stdout)
        try:
            p = os.path.normcase(os.path.realpath(os.fsdecode(path)))
        except (TypeError, ValueError):
            return False
        return any(p == r or p.startswith(r.rstrip(os.sep) + os.sep) for r in roots)

    def hook(event: str, args) -> None:
        if event.startswith(FORBIDDEN_EVENTS):
            raise Blocked(f"the analysis sandbox does not allow {event}")
        if event == "open":
            path, mode, flags = (tuple(args) + (None, None, None))[:3]
            writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or \
                      (isinstance(flags, int) and flags & WRITE_FLAGS)
            if writing:
                raise Blocked("the analysis sandbox does not allow writing files")
            if not allowed(path):
                raise Blocked(f"the analysis sandbox does not allow reading {os.fsdecode(path) if not isinstance(path, int) else path}")

    sys.addaudithook(hook)


def probe(name: str, target: str | None) -> dict:
    """Try one forbidden thing; report whether it was blocked."""
    try:
        if name == "network":
            import socket
            socket.create_connection((target or "127.0.0.1", 9), timeout=2)
        elif name == "dns":
            import socket
            socket.getaddrinfo(target or "example.com", 443)
        elif name == "write":
            with open(target, "w") as f:
                f.write("x")
        elif name == "read":
            with open(target, "rb") as f:
                f.read(1)
        elif name == "delete":
            os.remove(target)
        elif name == "subprocess":
            import subprocess
            subprocess.run([sys.executable, "-c", "pass"], check=False)
        elif name == "native":
            import ctypes
            ctypes.CDLL("msvcrt" if sys.platform == "win32" else "libc.so.6")
        elif name == "env":
            return {"blocked": False, "env": sorted(os.environ)}
        elif name == "memory":
            hog = bytearray(8 * 1024 ** 3)                  # 8 GB
            return {"blocked": False, "bytes": len(hog)}
        elif name == "cpu":
            while True:
                pass
        else:
            return {"blocked": False, "error": f"unknown probe {name}"}
    except (Blocked, MemoryError) as e:
        return {"blocked": True, "error": f"{type(e).__name__}: {e}"}
    except OSError as e:                                    # e.g. a refused connection: not blocked by us
        return {"blocked": False, "error": f"{type(e).__name__}: {e}"}
    return {"blocked": False}


def main() -> None:
    request = json.loads(sys.stdin.readline())
    limit_self(int(request["memory_mb"]), int(request["cpu_s"]))

    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("MPLBACKEND", "Agg")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot  # noqa: F401  (font cache is built now, before files are locked down)
    import numpy  # noqa: F401
    import pandas  # noqa: F401
    import powerlaw  # noqa: F401
    import scipy.stats  # noqa: F401

    import thiel_common  # noqa: F401
    from rag.analysis import charts, recipes

    charts.render({"series": [{"label": "", "x": [0, 1], "y": [0, 1]}]})   # load fonts while files may be read

    import site
    readable = [Path(sys.prefix), Path(sys.base_prefix), Path(sys.exec_prefix), *map(Path, site.getsitepackages()),
                ROOT / "rag", ROOT / "thiel_common.py", ROOT / "__pycache__", Path(request["panels"]),
                Path(matplotlib.get_cachedir()), Path(matplotlib.get_configdir())]
    forbid_writes()
    install_guard(readable)

    if "probe" in request:
        out = probe(request["probe"], request.get("target"))
    else:
        start = time.perf_counter()
        try:
            used, result = recipes.run(recipes.Panels(Path(request["panels"])), request["recipe"], request["params"])
            png = charts.render(result.chart) if result.chart else None
            import base64
            out = {"ok": True, "params": used, "values": {k: recipes._num(v) if not isinstance(v, str) else v
                                                         for k, v in result.values.items()},
                   "table": result.table, "chart": result.chart, "notes": result.notes, "sample": result.sample,
                   "png": base64.b64encode(png).decode("ascii") if png else None,
                   "ms": int((time.perf_counter() - start) * 1000)}
        except recipes.RecipeError as e:
            out = {"ok": False, "kind": "recipe", "error": str(e)}
    sys.stdout.write(json.dumps(out, allow_nan=False, default=str) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    try:
        main()
    except BaseException as e:                              # never a traceback with local paths on stdout
        sys.stdout.write(json.dumps({"ok": False, "kind": "internal", "error": type(e).__name__}) + "\n")
        sys.stdout.flush()
        sys.stderr.write(f"{type(e).__name__}: {e}\n")
        raise SystemExit(1)
