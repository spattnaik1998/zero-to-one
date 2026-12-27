"""Offline-only recovery drill. Run with the locked runtime Python and a trusted drill digest."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys

TOOLS = Path(__file__).resolve().parent


def audit_inventory(path):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in path.iterdir() if p.is_file()}


def rehearse(archive, digest, work):
    if not sys.flags.isolated or not __debug__:
        raise ValueError("Use the runtime Python with -I without optimization")
    work.mkdir(parents=True, exist_ok=False)
    durable = work / "durable"
    for name in ("first", "recovered"):
        target = work / name
        subprocess.run([sys.executable, "-I", TOOLS / "restore_check.py",
                        archive, digest, target, "--recovery-only"], check=True)
        replay = name == "recovered"
        subprocess.run([sys.executable, "-I", TOOLS / "offline_acceptance.py",
                        target, durable, *(["--replay"] if replay else [])], check=True)
        if not replay:
            before = audit_inventory(durable / "audit")
        elif not before or before != audit_inventory(durable / "audit"):
            raise ValueError("Durable audit changed during recovery")
    print("Recovery verified. Disposable drill only. Original audit unchanged.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("digest")
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    rehearse(args.archive.resolve(), args.digest, args.work.resolve())
