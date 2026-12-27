"""Restore a pinned archive and inspect it with the target Python. Never promote or activate."""
import argparse
from importlib.util import find_spec
import json
import os
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parent


def check_target(target, recovery_only=False):
    sys.path.insert(0, str(target))
    from rag import config, runtime
    from rag.eval.run import promotable
    from rag.release import open_release

    if config.ROOT != target or not runtime.packaged() or config.find_dotenv() is not None:
        raise ValueError("Expected an isolated packaged runtime")
    if any(find_spec(name) for name in ("research_data", "pyodbc", "pymssql")):
        raise ValueError("Unexpected SQL components")
    build = target / "build"
    if any(p.is_file() and p.stat().st_mode & 0o222 for p in build.rglob("*")):
        raise ValueError("Writable release evidence")
    folder, = (build / "releases").iterdir()
    settings = config.load_settings(environ={} if recovery_only else os.environ, dotenv={})
    if settings.build_dir.resolve() != build:
        raise ValueError("Build override points outside restored evidence")
    release = open_release(settings, folder.name)
    if not release.lineage:
        raise ValueError("Missing release lineage")
    fingerprint = runtime.fingerprint()
    eligible, _ = promotable(settings, release.release_id)
    if recovery_only:
        if eligible or (target / "RUNTIME").exists() or (build / "eval").exists():
            raise ValueError("Expected a recovery archive without evaluation evidence")
    else:
        if not eligible or not (target / "RUNTIME").is_file() or (
                target / "RUNTIME").read_text() != release.release_id:
            raise ValueError("Target lacks matching current evaluation approval")
        runtime.check_environment(settings)
    return dict(release=release.release_id, snapshot=release.manifest["snapshot_id"],
                runtime=fingerprint, evaluated=eligible, activated=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("digest")
    parser.add_argument("target", type=Path)
    parser.add_argument("--recovery-only", action="store_true", help="Require an unevaluated recovery copy")
    args = parser.parse_args()
    if not sys.flags.isolated or not __debug__:
        parser.error("Use the target interpreter with -I and without optimization")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(TOOLS))
    from fixture_ci import local_only
    from install_locked import verify
    from package_runtime import restore

    sys.addaudithook(local_only)
    verify("runtime")
    target = args.target.resolve()
    restore(args.archive, args.digest, target)
    print(json.dumps(check_target(target, args.recovery_only)))


if __name__ == "__main__":
    main()
