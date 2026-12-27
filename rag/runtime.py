"""Binding for SQL-free serving packages. The archive digest must be trusted independently."""
from datetime import datetime, timezone
from importlib.metadata import version, PackageNotFoundError
import json
import os
import platform
from pathlib import Path

from .config import ROOT
from .lineage import digest, identity
from .sources import sha256

LOCK = "requirements/runtime-win-py311.lock"


def files(root):
    paths = [root / "thiel_common.py", root / LOCK]
    paths.extend(root / "research_analysis" / name for name in ("__init__.py", "statistics.py", "transforms.py"))
    paths.extend((root / "rag").rglob("*.py"))
    paths.extend(root / "rag/serve/static" / name for name in ("app.css", "app.js", "index.html", "markdown.js"))
    return sorted(paths)


def fingerprint(root=ROOT):
    versions = {}
    for line in (root / LOCK).read_text(encoding="utf-8").splitlines():
        name, expected = line.split("==")
        try:
            actual = version(name)
        except PackageNotFoundError as exc:
            raise ValueError(f"Missing runtime dependency {name}") from exc
        if expected != actual:
            raise ValueError(f"Runtime dependency drift in {name}")
        versions[name] = actual
    if not versions:
        raise ValueError("Empty runtime lock")
    return digest(dict(python=platform.python_version(), packages=versions,
                       files={p.relative_to(root).as_posix(): sha256(p) for p in files(root)}))


def packaged(root=ROOT):
    return (root / "RUNTIME").exists() or not (root / "research_data").is_dir()


def check_environment(settings, environ=None, root=ROOT):
    """Deployment policy for real provider sessions, independent of release approval."""
    env = os.environ if environ is None else environ
    if any(env.get(key) for key in ("OPENAI_BASE_URL", "ANTHROPIC_BASE_URL",
                                    "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_BASE")):
        raise ValueError("Provider endpoint or authentication override in packaged environment")
    audit = settings.audit_dir.resolve()
    for directory in (root.resolve(), settings.build_dir.resolve()):
        if audit.is_relative_to(directory) or directory.is_relative_to(audit):
            raise ValueError("Set RAG_AUDIT_DIR to separate durable storage")


def binding(release, report, report_hash, health):
    if (not report.get("runtime_digest") or not report.get("accounting")
            or not health.get("ready") or health.get("blockers")
            or health["snapshot"] != release.manifest["snapshot_id"]
            or health["selections"] != len(release.lineage["snapshot"]["inputs"])):
        raise ValueError("Missing runtime evaluation or data clearance")
    return dict(release=identity(release.manifest), system=report["system"],
                runtime=report["runtime_digest"], report=report_hash,
                valid_until=health["valid_until_utc"])


def verify(settings, release, report, path, effort):
    rid = release.release_id
    record = json.loads((settings.build_dir / "trusted" / (rid + ".runtime")).read_bytes())
    if (record["release"] != identity(release.manifest) or record["report"] != sha256(path)
            or record["system"] != report["system"] or record["runtime"] != report["runtime_digest"]
            or not report.get("accounting") or record["runtime"] != fingerprint()
            or report["system"]["model"] != settings.claude_model
            or report["system"]["provider"] != settings.claude_provider
            or report["system"]["effort"] != effort):
        raise ValueError("Packaged evaluation mismatch")
    if datetime.fromisoformat(record["valid_until"]) <= datetime.now(timezone.utc):
        raise ValueError("Source clearance expired")
