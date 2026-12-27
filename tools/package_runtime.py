"""Build a private Windows staging archive or restore one against a trusted digest."""
import argparse
import hashlib
import json
from pathlib import Path, PureWindowsPath
import shutil
import stat
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pack(build, rid, archive, *, evaluated=False, limit=None):
    sys.path.insert(0, str(ROOT))
    from rag.config import load_settings
    from rag.release import open_release
    from rag import runtime
    from rag.eval.meter import EMBED

    settings = load_settings(environ={"RAG_BUILD_DIR": str(build.resolve()), "OPENAI_EMBEDDING_MODEL": EMBED}, dotenv={})
    rel = open_release(settings, rid)
    if not rel.lineage:
        raise ValueError("A verified snapshot release is required")
    paths = runtime.files(ROOT)
    if evaluated:
        from tools.audit_full import audit
        from tools.source_readiness import inspect_release
        if limit is None or not audit(build, limit, rid)["promotable"]:
            raise ValueError("Passing audited evaluation and explicit limit required")
        source = build / "eval" / rid / "report.json"
        raw = source.read_bytes()
        report = json.loads(raw)
        seal = (build / "trusted" / (rid + ".evaluation")).read_text().strip()
        if hashlib.sha256(raw).hexdigest() != seal or report["runtime_digest"] != runtime.fingerprint():
            raise ValueError("Evaluation or runtime changed before packaging")
        proof = runtime.binding(rel, report, seal, inspect_release(rel))
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as bundle:
        if evaluated:
            bundle.writestr("RUNTIME", rid)
            bundle.writestr(f"build/eval/{rid}/report.json", raw)
            bundle.writestr(f"build/trusted/{rid}.evaluation", seal)
            bundle.writestr(f"build/trusted/{rid}.runtime", json.dumps(proof))
        for path in sorted(paths):
            bundle.write(path, path.relative_to(ROOT))
        for path in sorted(rel.path.rglob("*")):
            if path.is_file():
                bundle.write(path, Path("build/releases") / rid / path.relative_to(rel.path))
        anchor = build / "trusted" / (rid + ".sha256")
        bundle.write(anchor, "build/trusted/" + anchor.name)
    return digest(archive)


def members(bundle):
    seen = set()
    for item in bundle.infolist():
        name = item.filename
        parts = name.split("/")
        if ("\\" in name or ":" in name or any(p in ("", ".", "..") or p.endswith((" ", "."))
                or PureWindowsPath(p).is_reserved() for p in parts)
                or name.casefold() in seen or stat.S_ISLNK(item.external_attr >> 16)):
            raise ValueError("Unsafe archive path")
        if any(p.lower().startswith(".env") or p.lower() in {
                "current", "audit", "research_data", ".git", "__pycache__"
        } or p.lower().endswith((".key", ".pem", ".pfx", ".pyc")) for p in parts):
            raise ValueError("Private or mutable file in runtime archive")
        seen.add(name.casefold())
    return bundle.infolist()


def restore(archive, expected, target):
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("Staging archive digest mismatch")
        with zipfile.ZipFile(stream) as bundle:
            entries = members(bundle)
            target.mkdir(parents=True, exist_ok=False)
            for item in entries:
                parts = item.filename.split("/")
                dest = target.joinpath(*parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(item) as source, dest.open("xb") as output:
                    shutil.copyfileobj(source, output)
                if parts[0] == "build":
                    dest.chmod(stat.S_IREAD)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("pack")
    create.add_argument("build", type=Path)
    create.add_argument("rid")
    create.add_argument("archive", type=Path)
    create.add_argument("--evaluated", action="store_true")
    create.add_argument("--limit-usd", type=float)
    install = commands.add_parser("restore")
    install.add_argument("archive", type=Path)
    install.add_argument("expected")
    install.add_argument("target", type=Path)
    args = parser.parse_args()
    if args.command == "pack":
        print(pack(args.build, args.rid, args.archive, evaluated=args.evaluated, limit=args.limit_usd))
    else:
        restore(args.archive, args.expected, args.target)
