"""F04/F05 deployment boundaries, without a live provider or installed SQL driver."""
from dataclasses import replace
import zipfile

import pytest

from rag import config, runtime
from tools.install_locked import FILES, pins, policy
from tools.package_runtime import digest, restore


def test_builder_inside_artifact_tree_is_rejected_before_rebuild(tmp_path, monkeypatch):
    from tools import sql_rebuild
    monkeypatch.setattr(sql_rebuild, "ROOT", tmp_path)
    monkeypatch.setattr(sql_rebuild.sys, "prefix", str(tmp_path / "build" / "env"))
    with pytest.raises(ValueError, match="Install the builder"):
        sql_rebuild.build(4)
    assert not (tmp_path / "build").exists()


def test_reviewed_locks():
    locks = policy()
    assert {"anthropic", "openai", "duckdb"} <= locks["runtime"].keys()
    assert "pyodbc" in locks["builder"]


@pytest.mark.parametrize("value", ["", "test>=1", "test==*", "test==1\nTest==2", "-r private.txt"])
def test_pin_format(tmp_path, value):
    path = tmp_path / "lock"
    path.write_text(value)
    with pytest.raises(ValueError):
        pins(path)


@pytest.mark.parametrize("bad", ["duckdb==2", "pyodbc==5", "pytest==9"])
def test_dependency_boundaries(tmp_path, bad):
    (tmp_path / FILES["builder"]).write_text("duckdb==1\npyodbc==5\npytest==9")
    (tmp_path / FILES["runtime"]).write_text(bad)
    with pytest.raises(ValueError):
        policy(tmp_path)


@pytest.mark.parametrize("path", ["rag/.env", ".env.production", "rag/client.pem", "build/audit/log",
                                  "build/releases/CURRENT", "research_data/database.py", "NUL", "rag/name."])
def test_exclusions_before_extraction(tmp_path, path):
    archive = tmp_path / "test.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("valid", "first")
        z.writestr(path, "rejected")
    with pytest.raises(ValueError):
        restore(archive, digest(archive), tmp_path / "target")
    assert not (tmp_path / "target").exists()


def test_duplicate_archive_member_case(tmp_path):
    archive = tmp_path / "test.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("rag/test.py", "first")
        z.writestr("RAG/test.py", "other")
    with pytest.raises(ValueError, match="Unsafe"):
        restore(archive, digest(archive), tmp_path / "target")


def test_packaged_credentials(tmp_path, monkeypatch):
    app = tmp_path / "app"
    app.mkdir()
    (tmp_path / ".env").write_text("OPENAI_API_KEY=parent")
    (app / ".env").write_text("OPENAI_API_KEY=local")
    monkeypatch.setattr(config, "ROOT", app)
    assert config.read_dotenv(app) == {}
    (app / "research_data").mkdir()
    assert config.read_dotenv(app)["OPENAI_API_KEY"] == "local"
    (app / "RUNTIME").touch()
    assert config.read_dotenv(app) == {}
    settings = config.load_settings({"OPENAI_API_KEY": "test-one", "ANTHROPIC_API_KEY": "test-two"}, {})
    assert "test-one" not in repr(settings) and "test-two" not in repr(settings)


@pytest.mark.parametrize("name", ["OPENAI_BASE_URL", "ANTHROPIC_BASE_URL",
                                  "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_BASE"])
def test_provider_environment(tmp_path, name):
    settings = replace(config.load_settings({}, {}), build_dir=tmp_path / "app/build",
                       audit_dir=tmp_path / "logs")
    runtime.check_environment(settings, {}, tmp_path / "app")
    with pytest.raises(ValueError, match="override"):
        runtime.check_environment(settings, {name: "unapproved"}, tmp_path / "app")


@pytest.mark.parametrize("path", ["app", "app/log", ".", "data", "data/log"])
def test_separate_audit_storage(tmp_path, path):
    settings = replace(config.load_settings({}, {}), build_dir=tmp_path / "data", audit_dir=tmp_path / path)
    with pytest.raises(ValueError, match="separate"):
        runtime.check_environment(settings, {}, tmp_path / "app")
