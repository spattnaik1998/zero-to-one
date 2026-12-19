"""Build a private Windows staging archive or restore one against a trusted digest."""
import argparse
import hashlib
from pathlib import Path
import stat
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pack(build, rid, archive):
    sys.path.insert(0, str(ROOT))
    from rag.config import load_settings
    from rag.release import open_release

    settings = load_settings(environ={"RAG_BUILD_DIR": str(build.resolve())}, dotenv={})
    rel = open_release(settings, rid)
    if not rel.lineage:
        raise ValueError("A verified snapshot release is required")
    paths = [ROOT / "thiel_common.py", ROOT / "requirements/runtime-win-py311.lock"]
    paths.extend(ROOT / "research_analysis" / name for name in ("__init__.py", "statistics.py", "transforms.py"))
    paths.extend((ROOT / "rag").rglob("*.py"))
    paths.extend(ROOT / "rag/serve/static" / name for name in ("app.css", "app.js", "index.html", "markdown.js"))
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(paths):
            bundle.write(path, path.relative_to(ROOT))
        for path in sorted(rel.path.rglob("*")):
            if path.is_file():
                bundle.write(path, Path("build/releases") / rid / path.relative_to(rel.path))
        anchor = build / "trusted" / (rid + ".sha256")
        bundle.write(anchor, "build/trusted/" + anchor.name)
    return digest(archive)


def restore(archive, expected, target):
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("Staging archive digest mismatch")
        with zipfile.ZipFile(stream) as bundle:
            target.mkdir(parents=True, exist_ok=False)
            for name in bundle.namelist():
                parts = name.split("/")
                if "\\" in name or ":" in name or any(p in ("", ".", "..") for p in parts):
                    raise ValueError("Unsafe archive path")
                dest = target.joinpath(*parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as output:
                    output.write(bundle.read(name))
                if parts[0] == "build":
                    dest.chmod(stat.S_IREAD)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("pack")
    create.add_argument("build", type=Path)
    create.add_argument("rid")
    create.add_argument("archive", type=Path)
    install = commands.add_parser("restore")
    install.add_argument("archive", type=Path)
    install.add_argument("expected")
    install.add_argument("target", type=Path)
    args = parser.parse_args()
    if args.command == "pack":
        print(pack(args.build, args.rid, args.archive))
    else:
        restore(args.archive, args.expected, args.target)
