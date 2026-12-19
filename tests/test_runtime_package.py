"""Public checks for the private staging archive boundary."""
import stat
import zipfile

import pytest

from tools.package_runtime import digest, restore


@pytest.mark.parametrize("path", ["../escape", "app/../../escape", "/escape", r"..\escape", "C:/escape", "file:stream"])
def test_restore_rejects_unsafe_paths(tmp_path, path):
    archive = tmp_path / "bundle.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(path, b"unsafe")
    with pytest.raises(ValueError, match="Unsafe"):
        restore(archive, digest(archive), tmp_path / "destination")
    assert not (tmp_path / "escape").exists()


def test_restore_is_pinned_read_only_and_cannot_overwrite(tmp_path):
    archive = tmp_path / "bundle.zip"
    target = tmp_path / "app"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("build/releases/test/file", b"evidence")
    expected = digest(archive)
    with pytest.raises(ValueError, match="digest"):
        restore(archive, "0" * 64, target)
    assert not target.exists()
    restore(archive, expected, target)
    evidence = target / "build/releases/test/file"
    assert evidence.read_bytes() == b"evidence"
    assert not evidence.stat().st_mode & 0o222
    with pytest.raises(FileExistsError):
        restore(archive, expected, target)
    evidence.chmod(stat.S_IREAD | stat.S_IWRITE)
