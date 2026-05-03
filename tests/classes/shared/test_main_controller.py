"""
Tests for module-level helpers in app.classes.shared.main_controller.
"""
import zipfile
import io

import pytest

from app.classes.shared.main_controller import (
    _escape_vars_java_path,
    _patch_variables_txt_java,
)


# ---------------------------------------------------------------------------
# _escape_vars_java_path
# ---------------------------------------------------------------------------

def test_escape_linux_path_unchanged(monkeypatch):
    monkeypatch.setattr("app.classes.shared.main_controller.sys.platform", "linux")
    assert _escape_vars_java_path("/usr/lib/jvm/java-8/bin/java") == "/usr/lib/jvm/java-8/bin/java"


def test_escape_windows_backslashes_and_colon(monkeypatch):
    monkeypatch.setattr("app.classes.shared.main_controller.sys.platform", "win32")
    result = _escape_vars_java_path("C:\\Program Files\\Java\\bin\\java.exe")
    assert result == "C\\:\\\\Program Files\\\\Java\\\\bin\\\\java.exe"


# ---------------------------------------------------------------------------
# _patch_variables_txt_java helpers
# ---------------------------------------------------------------------------

def _make_zip(tmp_path, content: str, name: str = "variables.txt") -> str:
    """Create a ZIP at tmp_path containing a single file with the given content."""
    zip_path = str(tmp_path / "pack.zip")
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(name, content.encode("utf-8"))
    return zip_path


def _read_vars(zip_path: str, name: str = "variables.txt") -> str:
    """Read the last-written copy of name from the ZIP (append mode means last wins)."""
    with zipfile.ZipFile(zip_path, "r") as zf:
        entries = [n for n in zf.namelist() if n == name or n.endswith("/" + name)]
        return zf.read(entries[-1]).decode("utf-8")


# ---------------------------------------------------------------------------
# _patch_variables_txt_java — JAVA= patching
# ---------------------------------------------------------------------------

def test_patch_returns_true_when_variables_txt_found(tmp_path):
    zip_path = _make_zip(tmp_path, "JAVA=java\nSKIP_JAVA_CHECK=false\n")
    assert _patch_variables_txt_java(zip_path, "/usr/bin/java8") is True


def test_patch_returns_false_when_no_variables_txt(tmp_path):
    zip_path = str(tmp_path / "pack.zip")
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("start.sh", "#!/bin/bash\n")
    assert _patch_variables_txt_java(zip_path, "/usr/bin/java8") is False


def test_patch_returns_false_for_nonexistent_zip(tmp_path):
    assert _patch_variables_txt_java(str(tmp_path / "missing.zip"), "/usr/bin/java") is False


def test_patch_updates_java_line(tmp_path):
    zip_path = _make_zip(tmp_path, 'JAVA="java"\nSKIP_JAVA_CHECK=false\nJAVA_ARGS="-Xmx4G"\n')
    _patch_variables_txt_java(zip_path, "/usr/lib/jvm/java-8/bin/java")
    content = _read_vars(zip_path)
    assert 'JAVA="/usr/lib/jvm/java-8/bin/java"' in content


def test_patch_preserves_other_lines(tmp_path):
    zip_path = _make_zip(tmp_path, 'JAVA="java"\nSKIP_JAVA_CHECK=false\nJAVA_ARGS="-Xmx4G"\n')
    _patch_variables_txt_java(zip_path, "/usr/lib/jvm/java-8/bin/java")
    content = _read_vars(zip_path)
    assert 'JAVA_ARGS="-Xmx4G"' in content


# ---------------------------------------------------------------------------
# _patch_variables_txt_java — SKIP_JAVA_CHECK patching
# ---------------------------------------------------------------------------

def test_patch_sets_skip_java_check_true(tmp_path):
    zip_path = _make_zip(tmp_path, 'JAVA="java"\nSKIP_JAVA_CHECK=false\n')
    _patch_variables_txt_java(zip_path, "/usr/lib/jvm/java-8/bin/java")
    content = _read_vars(zip_path)
    assert "SKIP_JAVA_CHECK=true" in content
    assert "SKIP_JAVA_CHECK=false" not in content


def test_patch_skip_java_check_already_true_stays_true(tmp_path):
    zip_path = _make_zip(tmp_path, 'JAVA="java"\nSKIP_JAVA_CHECK=true\n')
    _patch_variables_txt_java(zip_path, "/usr/lib/jvm/java-8/bin/java")
    content = _read_vars(zip_path)
    assert "SKIP_JAVA_CHECK=true" in content


def test_patch_skip_java_check_missing_leaves_no_line(tmp_path):
    """If SKIP_JAVA_CHECK is absent from variables.txt it stays absent (not injected)."""
    zip_path = _make_zip(tmp_path, 'JAVA="java"\nJAVA_ARGS="-Xmx4G"\n')
    _patch_variables_txt_java(zip_path, "/usr/lib/jvm/java-8/bin/java")
    content = _read_vars(zip_path)
    assert "SKIP_JAVA_CHECK" not in content


# ---------------------------------------------------------------------------
# _patch_variables_txt_java — nested path inside ZIP
# ---------------------------------------------------------------------------

def test_patch_handles_nested_variables_txt(tmp_path):
    zip_path = str(tmp_path / "pack.zip")
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("server/variables.txt", 'JAVA="java"\nSKIP_JAVA_CHECK=false\n')
    _patch_variables_txt_java(zip_path, "/usr/lib/jvm/java-8/bin/java")
    content = _read_vars(zip_path, name="server/variables.txt")
    assert 'JAVA="/usr/lib/jvm/java-8/bin/java"' in content
    assert "SKIP_JAVA_CHECK=true" in content
