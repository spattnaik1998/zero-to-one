"""Create a new, exact Windows builder or serving environment. Offline by default."""
import argparse
from importlib.metadata import distributions
import json
from pathlib import Path
import platform
import re
import subprocess
import sys

LOCKS = Path(__file__).resolve().parents[1] / "requirements"
FILES = {"builder": "private-win-py311.lock", "runtime": "runtime-win-py311.lock"}


def canonical(name):
    return re.sub("[-_.]+", "-", name).lower()


def pins(path):
    packages = {}
    for line in path.read_text(encoding="utf8").splitlines():
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*==[0-9]+(?:\.[0-9]+)*", line):
            raise ValueError("Expected exact numeric dependency pins")
        name, version = line.split("==")
        name = canonical(name)
        if name in packages:
            raise ValueError("Duplicate package pin")
        packages[name] = version
    if not packages:
        raise ValueError("Empty dependency lock")
    return packages


def policy(folder=LOCKS):
    builder, runtime = (pins(folder / FILES[k]) for k in ("builder", "runtime"))
    if not runtime.items() <= builder.items():
        raise ValueError("Builder and runtime versions differ")
    if "pyodbc" not in builder or {"pyodbc", "pymssql", "pytest"} & runtime.keys():
        raise ValueError("Invalid builder/runtime separation")
    return {"builder": builder, "runtime": runtime}


def verify(role):
    expected = policy()[role]
    actual = sorted((canonical(d.metadata["Name"]), d.version) for d in distributions())
    if platform.python_version() != "3.11.0" or actual != sorted(expected.items()):
        raise ValueError("Unexpected interpreter or dependency inventory")
    print(json.dumps(dict(role=role, python=platform.python_version(), packages=len(actual))))


def install(role, target, online=False):
    policy()
    if sys.platform != "win32":
        raise ValueError("These reviewed locks are for Windows only")
    target.mkdir(parents=True, exist_ok=False)
    env = target / "env"
    python = env / "Scripts/python.exe"
    uv = ["uv", "--no-config", "--no-python-downloads"] + ([] if online else ["--offline"])
    subprocess.run([*uv, "venv", "--python", "3.11.0", env], check=True)
    subprocess.run([*uv, "pip", "sync", "--python", python, LOCKS / FILES[role]], check=True)
    subprocess.run([*uv, "pip", "check", "--python", python], check=True)
    subprocess.run([python, "-I", Path(__file__).resolve(), role, "--verify"], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=FILES)
    parser.add_argument("target", type=Path, nargs="?")
    parser.add_argument("--online", action="store_true", help="Permit package registry downloads")
    parser.add_argument("--verify", action="store_true", help="Inspect this interpreter without changing it")
    args = parser.parse_args()
    if args.verify:
        if args.target or args.online or not sys.flags.isolated:
            parser.error("Use python -I and omit target and --online for verification")
        verify(args.role)
    elif args.target:
        install(args.role, args.target.resolve(), args.online)
    else:
        parser.error("Supply a new target directory")
