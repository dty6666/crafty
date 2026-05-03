"""
Tests for ApiCraftyModpackFetchHandler.post() and ApiCraftyModpackStatusHandler.get()

Handler auth_data tuple: (_, crafty_permissions, _, superuser, exec_user, _)
"""
import json
import zipfile
from pathlib import Path
from unittest.mock import MagicMock as Mock, patch

import pytest
import app.classes.web.routes.api.crafty.modpack.index as _modpack_mod


@pytest.fixture(autouse=True)
def _clear_state():
    _modpack_mod._active_downloads.clear()
    _modpack_mod._download_state.clear()
    yield
    _modpack_mod._active_downloads.clear()
    _modpack_mod._download_state.clear()

from app.classes.models.crafty_permissions import EnumPermissionsCrafty
from app.classes.helpers.helpers import Helpers
from app.classes.shared.curseforge_helper import CurseForgeError, CurseForgeHelper
from app.classes.web.routes.api.crafty.modpack.index import (
    ApiCraftyModpackFetchHandler,
    ApiCraftyModpackStatusHandler,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_handler(tmp_path, permissions=None, body=None, saved_cf_key=""):
    """Return a minimally wired handler instance."""
    if permissions is None:
        permissions = [EnumPermissionsCrafty.SERVER_CREATION]
    if body is None:
        body = {
            "modpack_input": "all-the-mods-10",
            "api_key": "test-key",
            "save_key": False,
        }

    auth_data = (
        [],
        permissions,
        [],
        False,
        {"user_id": 1, "superuser": False, "lang": "en_EN"},
        "",
    )

    controller = Mock()
    controller.project_root = tmp_path

    helper = Mock()
    helper.get_setting = Mock(side_effect=lambda key, default="": saved_cf_key if key == "curseforge_api_key" else default)
    helper.validate_traversal = Helpers.validate_traversal

    handler = ApiCraftyModpackFetchHandler.__new__(ApiCraftyModpackFetchHandler)
    handler.request = Mock()
    handler.request.body = json.dumps(body).encode()
    handler.controller = controller
    handler.helper = helper
    handler.authenticate_user = Mock(return_value=auth_data)
    handler.finish_json = Mock()
    return handler


def _good_mod():
    return {"id": 12345, "name": "All The Mods 10", "slug": "all-the-mods-10"}


def _good_pack_file():
    return {
        "id": 999,
        "fileLength": 500_000_000,
        "displayName": "1.2.0",
        "gameVersions": ["1.21.1", "Forge"],
        "downloadUrl": "https://edge.forgecdn.net/files/999/atm10.zip",
    }


# ---------------------------------------------------------------------------
# Authentication / permissions
# ---------------------------------------------------------------------------

def test_post_returns_error_when_not_authenticated(tmp_path):
    handler = _make_handler(tmp_path)
    handler.authenticate_user = Mock(return_value=None)

    handler.post()

    handler.finish_json.assert_not_called()


def test_post_returns_error_when_missing_server_creation_permission(tmp_path):
    handler = _make_handler(tmp_path, permissions=[])

    handler.post()

    handler.finish_json.assert_called_once()
    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "NOT_AUTHORIZED"


# ---------------------------------------------------------------------------
# Request body validation
# ---------------------------------------------------------------------------

def test_post_returns_error_on_invalid_json(tmp_path):
    handler = _make_handler(tmp_path)
    handler.request.body = b"not-json"

    handler.post()

    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "INVALID_JSON"


def test_post_returns_error_when_no_api_key(tmp_path):
    handler = _make_handler(tmp_path, body={"modpack_input": "atm10", "api_key": "", "save_key": False})

    handler.post()

    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "CF_API_KEY_REQUIRED"


def test_post_uses_saved_key_when_body_key_empty(tmp_path):
    """A saved key in settings is sufficient even with no body key."""
    handler = _make_handler(
        tmp_path,
        body={"modpack_input": "atm10", "api_key": "", "save_key": False},
        saved_cf_key="saved-key-123",
    )

    cf = Mock()
    cf.search_or_get_mod = Mock(return_value=_good_mod())
    cf.get_server_pack_file = Mock(return_value=_good_pack_file())
    cf.get_download_url = Mock(return_value="https://edge.forgecdn.net/files/999/atm10.zip")

    with patch("app.classes.web.routes.api.crafty.modpack.index.CurseForgeHelper", return_value=cf):
        with patch("shutil.disk_usage") as mock_du:
            mock_du.return_value = Mock(free=10_000_000_000)
            with patch("threading.Thread") as mock_thread:
                mock_thread.return_value = Mock()
                handler.post()

    args = handler.finish_json.call_args[0]
    assert args[0] == 200
    assert args[1]["status"] == "ok"


# ---------------------------------------------------------------------------
# Duplicate download guard
# ---------------------------------------------------------------------------

def test_post_rejects_duplicate_download_for_same_user(tmp_path):
    import app.classes.web.routes.api.crafty.modpack.index as mod
    mod._active_downloads.add(1)
    try:
        handler = _make_handler(tmp_path)
        handler.post()
        args = handler.finish_json.call_args[0]
        assert args[0] == 400
        assert args[1]["error"] == "DOWNLOAD_IN_PROGRESS"
    finally:
        mod._active_downloads.discard(1)


# ---------------------------------------------------------------------------
# CurseForge lookup failures
# ---------------------------------------------------------------------------

def test_post_returns_error_when_modpack_not_found(tmp_path):
    handler = _make_handler(tmp_path)

    cf = Mock()
    cf.search_or_get_mod = Mock(
        side_effect=CurseForgeError("CF_MODPACK_NOT_FOUND", "No modpack found")
    )

    with patch("app.classes.web.routes.api.crafty.modpack.index.CurseForgeHelper", return_value=cf):
        handler.post()

    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "CF_MODPACK_NOT_FOUND"


def test_post_returns_error_when_no_server_pack(tmp_path):
    handler = _make_handler(tmp_path)

    cf = Mock()
    cf.search_or_get_mod = Mock(return_value=_good_mod())
    cf.get_server_pack_file = Mock(
        side_effect=CurseForgeError("CF_NO_SERVER_PACK", "No server pack available")
    )

    with patch("app.classes.web.routes.api.crafty.modpack.index.CurseForgeHelper", return_value=cf):
        handler.post()

    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "CF_NO_SERVER_PACK"


def test_post_returns_error_for_invalid_api_key(tmp_path):
    handler = _make_handler(tmp_path)

    cf = Mock()
    cf.search_or_get_mod = Mock(
        side_effect=CurseForgeError("CF_INVALID_API_KEY", "Invalid key")
    )

    with patch("app.classes.web.routes.api.crafty.modpack.index.CurseForgeHelper", return_value=cf):
        handler.post()

    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "CF_INVALID_API_KEY"


# ---------------------------------------------------------------------------
# Disk space check
# ---------------------------------------------------------------------------

def test_post_returns_error_when_insufficient_disk_space(tmp_path):
    handler = _make_handler(tmp_path)

    cf = Mock()
    cf.search_or_get_mod = Mock(return_value=_good_mod())
    cf.get_server_pack_file = Mock(return_value=_good_pack_file())

    with patch("app.classes.web.routes.api.crafty.modpack.index.CurseForgeHelper", return_value=cf):
        with patch("shutil.disk_usage") as mock_du:
            # file_size=500MB, need 1.25GB free; give only 100MB
            mock_du.return_value = Mock(free=100_000_000)
            handler.post()

    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "INSUFFICIENT_DISK_SPACE"


# ---------------------------------------------------------------------------
# Successful POST — spawns thread and returns 200
# ---------------------------------------------------------------------------

def test_post_success_returns_ok_and_spawns_thread(tmp_path):
    handler = _make_handler(tmp_path)

    cf = Mock()
    cf.search_or_get_mod = Mock(return_value=_good_mod())
    cf.get_server_pack_file = Mock(return_value=_good_pack_file())

    with patch("app.classes.web.routes.api.crafty.modpack.index.CurseForgeHelper", return_value=cf):
        with patch("shutil.disk_usage") as mock_du:
            mock_du.return_value = Mock(free=10_000_000_000)
            with patch("threading.Thread") as mock_thread:
                t = Mock()
                mock_thread.return_value = t
                handler.post()
                t.start.assert_called_once()

    args = handler.finish_json.call_args[0]
    assert args[0] == 200
    assert args[1]["status"] == "ok"
    data = args[1]["data"]
    assert "archive_name" in data
    assert data["cf_mod_id"] == 12345
    assert data["cf_file_id"] == 999


def test_post_success_response_includes_minecraft_version(tmp_path):
    handler = _make_handler(tmp_path)

    cf = Mock()
    cf.search_or_get_mod = Mock(return_value=_good_mod())
    cf.get_server_pack_file = Mock(return_value=_good_pack_file())

    with patch("app.classes.web.routes.api.crafty.modpack.index.CurseForgeHelper", return_value=cf):
        with patch("shutil.disk_usage") as mock_du:
            mock_du.return_value = Mock(free=10_000_000_000)
            with patch("threading.Thread"):
                handler.post()

    data = handler.finish_json.call_args[0][1]["data"]
    assert data["minecraft_version"] == "1.21.1"


def test_post_saves_api_key_after_successful_lookup(tmp_path):
    handler = _make_handler(
        tmp_path,
        body={"modpack_input": "atm10", "api_key": "new-key", "save_key": True},
    )

    cf = Mock()
    cf.search_or_get_mod = Mock(return_value=_good_mod())
    cf.get_server_pack_file = Mock(return_value=_good_pack_file())

    with patch("app.classes.web.routes.api.crafty.modpack.index.CurseForgeHelper", return_value=cf):
        with patch("shutil.disk_usage") as mock_du:
            mock_du.return_value = Mock(free=10_000_000_000)
            with patch("threading.Thread"):
                handler.post()

    handler.controller.set_config_json.assert_called_once_with({"curseforge_api_key": "new-key"})


def test_post_does_not_save_key_when_save_key_false(tmp_path):
    handler = _make_handler(
        tmp_path,
        body={"modpack_input": "atm10", "api_key": "new-key", "save_key": False},
    )

    cf = Mock()
    cf.search_or_get_mod = Mock(return_value=_good_mod())
    cf.get_server_pack_file = Mock(return_value=_good_pack_file())

    with patch("app.classes.web.routes.api.crafty.modpack.index.CurseForgeHelper", return_value=cf):
        with patch("shutil.disk_usage") as mock_du:
            mock_du.return_value = Mock(free=10_000_000_000)
            with patch("threading.Thread"):
                handler.post()

    handler.controller.set_config_json.assert_not_called()


# ---------------------------------------------------------------------------
# _run_download — WebSocket broadcasts
# ---------------------------------------------------------------------------

def test_run_download_broadcasts_complete_on_success(tmp_path):
    """_run_download broadcasts modpack_download_complete after a valid ZIP."""
    import zipfile as zf

    archive = tmp_path / "pack-999.zip"
    with zf.ZipFile(archive, "w") as z:
        z.writestr("server.jar", "")

    handler = ApiCraftyModpackFetchHandler.__new__(ApiCraftyModpackFetchHandler)
    handler.helper = Mock()

    ws = Mock()
    with patch("app.classes.web.routes.api.crafty.modpack.index.WebSocketManager", return_value=ws):
        with patch("urllib.request.urlopen") as mock_open:
            content = archive.read_bytes()
            mock_resp = Mock()
            mock_resp.__enter__ = Mock(return_value=mock_resp)
            mock_resp.__exit__ = Mock(return_value=False)
            mock_resp.read = Mock(side_effect=[content, b""])
            mock_resp.headers = {"Content-Length": str(len(content))}
            mock_open.return_value = mock_resp

            cf = Mock()
            cf.detect_launch_info = Mock(return_value={
                "jarfile": "server.jar", "launch_script": "",
                "jar_candidates": ["server.jar"], "script_candidates": [], "is_installer": False,
            })

            handler._run_download(
                user_id=1,
                download_url="https://edge.forgecdn.net/files/999/pack.zip",
                staging_dir=tmp_path,
                archive_name="pack-999.zip",
                total_size=len(content),
                cf=cf,
            )

    ws.broadcast_user.assert_called_with(
        1,
        "modpack_download_complete",
        {
            "archive_name": "pack-999.zip",
            "detected_jar": "server.jar",
            "launch_script": "",
            "jar_candidates": ["server.jar"],
            "script_candidates": [],
            "is_installer": False,
            "detected_loader": None,
        },
    )


def test_run_download_broadcasts_error_on_invalid_zip(tmp_path):
    """_run_download broadcasts modpack_download_error when the download is not a ZIP."""
    bad_file = tmp_path / "pack-999.zip"
    bad_file.write_bytes(b"this is not a zip file")

    handler = ApiCraftyModpackFetchHandler.__new__(ApiCraftyModpackFetchHandler)
    handler.helper = Mock()

    ws = Mock()
    with patch("app.classes.web.routes.api.crafty.modpack.index.WebSocketManager", return_value=ws):
        with patch("urllib.request.urlopen") as mock_open:
            content = bad_file.read_bytes()
            mock_resp = Mock()
            mock_resp.__enter__ = Mock(return_value=mock_resp)
            mock_resp.__exit__ = Mock(return_value=False)
            mock_resp.read = Mock(side_effect=[content, b""])
            mock_resp.headers = {"Content-Length": str(len(content))}
            mock_open.return_value = mock_resp

            handler._run_download(
                user_id=1,
                download_url="https://edge.forgecdn.net/files/999/pack.zip",
                staging_dir=tmp_path,
                archive_name="pack-999.zip",
                total_size=len(content),
                cf=Mock(),
            )

    ws.broadcast_user.assert_called_with(
        1,
        "modpack_download_error",
        {"error": "INVALID_ZIP_FILE"},
    )


def test_run_download_removes_user_from_active_downloads_on_completion(tmp_path):
    import app.classes.web.routes.api.crafty.modpack.index as mod
    import zipfile as zf

    archive = tmp_path / "pack-999.zip"
    with zf.ZipFile(archive, "w") as z:
        z.writestr("server.jar", "")

    mod._active_downloads.add(99)

    handler = ApiCraftyModpackFetchHandler.__new__(ApiCraftyModpackFetchHandler)
    handler.helper = Mock()

    with patch("app.classes.web.routes.api.crafty.modpack.index.WebSocketManager", return_value=Mock()):
        with patch("urllib.request.urlopen") as mock_open:
            content = archive.read_bytes()
            mock_resp = Mock()
            mock_resp.__enter__ = Mock(return_value=mock_resp)
            mock_resp.__exit__ = Mock(return_value=False)
            mock_resp.read = Mock(side_effect=[content, b""])
            mock_resp.headers = {"Content-Length": str(len(content))}
            mock_open.return_value = mock_resp

            cf = Mock()
            cf.detect_launch_info = Mock(return_value={
                "jarfile": "server.jar", "launch_script": "",
                "jar_candidates": ["server.jar"], "script_candidates": [], "is_installer": False,
            })

            handler._run_download(
                user_id=99,
                download_url="https://edge.forgecdn.net/files/999/pack.zip",
                staging_dir=tmp_path,
                archive_name="pack-999.zip",
                total_size=0,
                cf=cf,
            )

    assert 99 not in mod._active_downloads


# ---------------------------------------------------------------------------
# _run_download — _download_state is written
# ---------------------------------------------------------------------------

def test_run_download_sets_state_to_complete_on_success(tmp_path):
    import app.classes.web.routes.api.crafty.modpack.index as mod
    import zipfile as zf

    archive = tmp_path / "pack-999.zip"
    with zf.ZipFile(archive, "w") as z:
        z.writestr("server.jar", "")

    handler = ApiCraftyModpackFetchHandler.__new__(ApiCraftyModpackFetchHandler)
    handler.helper = Mock()

    with patch("app.classes.web.routes.api.crafty.modpack.index.WebSocketManager", return_value=Mock()):
        with patch("urllib.request.urlopen") as mock_open:
            content = archive.read_bytes()
            mock_resp = Mock()
            mock_resp.__enter__ = Mock(return_value=mock_resp)
            mock_resp.__exit__ = Mock(return_value=False)
            mock_resp.read = Mock(side_effect=[content, b""])
            mock_resp.headers = {"Content-Length": str(len(content))}
            mock_open.return_value = mock_resp

            cf = Mock()
            cf.detect_launch_info = Mock(return_value={
                "jarfile": "server.jar", "launch_script": "start.sh",
                "jar_candidates": ["server.jar"], "script_candidates": ["start.sh"],
                "is_installer": False,
            })

            handler._run_download(
                user_id=7,
                download_url="https://edge.forgecdn.net/files/999/pack.zip",
                staging_dir=tmp_path,
                archive_name="pack-999.zip",
                total_size=len(content),
                cf=cf,
            )

    state = mod._download_state.get(7)
    assert state is not None
    assert state["status"] == "complete"
    assert state["detected_jar"] == "server.jar"
    assert state["jar_candidates"] == ["server.jar"]
    assert state["is_installer"] is False


def test_run_download_sets_state_to_error_on_invalid_zip(tmp_path):
    import app.classes.web.routes.api.crafty.modpack.index as mod

    bad_file = tmp_path / "pack-999.zip"
    bad_file.write_bytes(b"not a zip")

    handler = ApiCraftyModpackFetchHandler.__new__(ApiCraftyModpackFetchHandler)
    handler.helper = Mock()

    with patch("app.classes.web.routes.api.crafty.modpack.index.WebSocketManager", return_value=Mock()):
        with patch("urllib.request.urlopen") as mock_open:
            content = bad_file.read_bytes()
            mock_resp = Mock()
            mock_resp.__enter__ = Mock(return_value=mock_resp)
            mock_resp.__exit__ = Mock(return_value=False)
            mock_resp.read = Mock(side_effect=[content, b""])
            mock_resp.headers = {"Content-Length": str(len(content))}
            mock_open.return_value = mock_resp

            handler._run_download(
                user_id=8,
                download_url="https://edge.forgecdn.net/files/999/pack.zip",
                staging_dir=tmp_path,
                archive_name="pack-999.zip",
                total_size=len(content),
                cf=Mock(),
            )

    assert mod._download_state.get(8, {}).get("status") == "error"


# ---------------------------------------------------------------------------
# ApiCraftyModpackStatusHandler.get()
# ---------------------------------------------------------------------------

def _make_status_handler(user_id=5):
    auth_data = ([], [], [], False, {"user_id": user_id, "superuser": False, "lang": "en_EN"}, "")
    handler = ApiCraftyModpackStatusHandler.__new__(ApiCraftyModpackStatusHandler)
    handler.authenticate_user = Mock(return_value=auth_data)
    handler.finish_json = Mock()
    return handler


def test_status_returns_idle_when_no_state():
    handler = _make_status_handler(user_id=42)
    with patch("app.classes.web.routes.api.crafty.modpack.index.Helpers") as MockHelpers:
        MockHelpers.find_java_installs.return_value = []
        handler.get()
    args = handler.finish_json.call_args[0]
    assert args[0] == 200
    assert args[1]["data"]["status"] == "idle"


def test_status_returns_downloading_state():
    import app.classes.web.routes.api.crafty.modpack.index as mod
    mod._download_state[55] = {"status": "downloading", "percent": 42}

    handler = _make_status_handler(user_id=55)
    with patch("app.classes.web.routes.api.crafty.modpack.index.Helpers") as MockHelpers:
        MockHelpers.find_java_installs.return_value = []
        handler.get()

    data = handler.finish_json.call_args[0][1]["data"]
    assert data["status"] == "downloading"
    assert data["percent"] == 42


def test_status_returns_complete_state_with_jar_candidates():
    import app.classes.web.routes.api.crafty.modpack.index as mod
    mod._download_state[66] = {
        "status": "complete",
        "percent": 100,
        "detected_jar": "forge-installer.jar",
        "jar_candidates": ["forge-installer.jar", "server.jar"],
        "is_installer": True,
        "error": None,
    }

    handler = _make_status_handler(user_id=66)
    with patch("app.classes.web.routes.api.crafty.modpack.index.Helpers") as MockHelpers:
        MockHelpers.find_java_installs.return_value = []
        handler.get()

    data = handler.finish_json.call_args[0][1]["data"]
    assert data["status"] == "complete"
    assert data["detected_jar"] == "forge-installer.jar"
    assert "forge-installer.jar" in data["jar_candidates"]
    assert data["is_installer"] is True


def test_status_returns_error_state():
    import app.classes.web.routes.api.crafty.modpack.index as mod
    mod._download_state[77] = {"status": "error", "error": "INVALID_ZIP_FILE"}

    handler = _make_status_handler(user_id=77)
    with patch("app.classes.web.routes.api.crafty.modpack.index.Helpers") as MockHelpers:
        MockHelpers.find_java_installs.return_value = []
        handler.get()

    data = handler.finish_json.call_args[0][1]["data"]
    assert data["status"] == "error"
    assert data["error"] == "INVALID_ZIP_FILE"


def test_status_includes_java_versions():
    handler = _make_status_handler(user_id=88)
    with patch("app.classes.web.routes.api.crafty.modpack.index.Helpers") as MockHelpers:
        MockHelpers.find_java_installs.return_value = [
            "/usr/lib/jvm/java-21-openjdk-amd64/bin/java",
            "/usr/lib/jvm/java-11-openjdk-amd64/bin/java",
        ]
        handler.get()

    data = handler.finish_json.call_args[0][1]["data"]
    assert "/usr/lib/jvm/java-21-openjdk-amd64/bin/java" in data["java_versions"]
    assert "/usr/lib/jvm/java-11-openjdk-amd64/bin/java" in data["java_versions"]


def test_status_filters_empty_java_version_strings():
    handler = _make_status_handler(user_id=99)
    with patch("app.classes.web.routes.api.crafty.modpack.index.Helpers") as MockHelpers:
        MockHelpers.find_java_installs.return_value = ["/usr/bin/java", "", None, "  "]
        handler.get()

    data = handler.finish_json.call_args[0][1]["data"]
    # empty / None entries should be filtered out
    assert "" not in data["java_versions"]
    assert None not in data["java_versions"]


def test_status_unauthenticated_returns_early():
    handler = _make_status_handler()
    handler.authenticate_user = Mock(return_value=None)
    with patch("app.classes.web.routes.api.crafty.modpack.index.Helpers"):
        handler.get()
    handler.finish_json.assert_not_called()


# ---------------------------------------------------------------------------
# ApiCraftyModpackInstallLoaderHandler
# ---------------------------------------------------------------------------

from app.classes.web.routes.api.crafty.modpack.index import ApiCraftyModpackInstallLoaderHandler


def _bucket_data():
    return {
        "Mc_java_servers": {
            "types": {
                "forge-installer": {
                    "versions": {
                        "1.20.1-47.4.18": {},
                        "1.21.1-51.0.0":  {},
                    }
                },
                "fabric": {
                    "versions": {
                        "1.20.1-0.15.11": {},
                    }
                },
            }
        }
    }


def _make_install_loader_handler(body=None, permissions=None):
    if permissions is None:
        permissions = [EnumPermissionsCrafty.SERVER_CREATION]
    if body is None:
        body = {
            "server_id":      "abc-123",
            "loader_type":    "forge-installer",
            "loader_version": "1.20.1-47.4.18",
            "java_selection": "java",
        }

    auth_data = (
        [], permissions, [], False,
        {"user_id": 1, "superuser": False, "lang": "en_EN"}, "",
    )

    server_obj = Mock()
    server_obj.path = "/srv/crafty/servers/abc-123"
    server_obj.execution_command = ""

    controller = Mock()
    controller.servers.get_server_obj = Mock(return_value=server_obj)
    controller.servers.update_server = Mock()
    controller.big_bucket.get_bucket_data = Mock(return_value=_bucket_data())
    controller.big_bucket.download_jar = Mock()

    helper = Mock()
    helper.get_execution_java = Mock(return_value=None)

    handler = ApiCraftyModpackInstallLoaderHandler.__new__(ApiCraftyModpackInstallLoaderHandler)
    handler.request = Mock()
    handler.request.body = json.dumps(body).encode()
    handler.controller = controller
    handler.helper = helper
    handler.authenticate_user = Mock(return_value=auth_data)
    handler.finish_json = Mock()
    return handler


def test_install_loader_unauthenticated_returns_early():
    handler = _make_install_loader_handler()
    handler.authenticate_user = Mock(return_value=None)
    handler.post()
    handler.finish_json.assert_not_called()


def test_install_loader_missing_permission_returns_error():
    handler = _make_install_loader_handler(permissions=[])
    handler.post()
    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "NOT_AUTHORIZED"


def test_install_loader_invalid_json_returns_error():
    handler = _make_install_loader_handler()
    handler.request.body = b"not-json"
    handler.post()
    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "INVALID_JSON"


def test_install_loader_missing_server_id_returns_error():
    handler = _make_install_loader_handler(body={
        "loader_type": "forge-installer", "loader_version": "1.20.1-47.4.18"
    })
    handler.post()
    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "MISSING_FIELDS"


def test_install_loader_missing_loader_type_returns_error():
    handler = _make_install_loader_handler(body={
        "server_id": "abc", "loader_version": "1.20.1-47.4.18"
    })
    handler.post()
    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "MISSING_FIELDS"


def test_install_loader_server_not_found_returns_error():
    handler = _make_install_loader_handler()
    handler.controller.servers.get_server_obj = Mock(side_effect=Exception("not found"))
    handler.post()
    args = handler.finish_json.call_args[0]
    assert args[0] == 404
    assert args[1]["error"] == "SERVER_NOT_FOUND"


def test_install_loader_unknown_loader_type_returns_error():
    handler = _make_install_loader_handler(body={
        "server_id": "abc-123",
        "loader_type": "unknown-loader",
        "loader_version": "1.20.1-47.4.18",
    })
    handler.post()
    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "LOADER_NOT_IN_CACHE"


def test_install_loader_version_not_found_returns_error():
    handler = _make_install_loader_handler(body={
        "server_id": "abc-123",
        "loader_type": "forge-installer",
        "loader_version": "9.99.9-does-not-exist",
    })
    handler.post()
    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "LOADER_VERSION_NOT_FOUND"


def test_install_loader_success_returns_ok():
    handler = _make_install_loader_handler()
    with patch("app.classes.web.routes.api.crafty.modpack.index.ServersController") as MockSC:
        handler.post()
    args = handler.finish_json.call_args[0]
    assert args[0] == 200
    assert args[1]["status"] == "ok"
    data = args[1]["data"]
    assert data["installer_filename"] == "forge-installer-1.20.1-47.4.18.jar"
    assert "--installServer" in data["execution_command"]


def test_install_loader_success_calls_download_jar():
    handler = _make_install_loader_handler()
    with patch("app.classes.web.routes.api.crafty.modpack.index.ServersController"):
        handler.post()
    assert handler.controller.big_bucket.download_jar.called
    call_args = handler.controller.big_bucket.download_jar.call_args[0]
    assert call_args[1] == "forge-installer"
    assert call_args[2] == "1.20.1-47.4.18"
    assert call_args[4] == "abc-123"


def test_install_loader_success_sets_execution_command():
    handler = _make_install_loader_handler()
    server_obj = handler.controller.servers.get_server_obj.return_value
    with patch("app.classes.web.routes.api.crafty.modpack.index.ServersController"):
        handler.post()
    assert "forge-installer-1.20.1-47.4.18.jar" in server_obj.execution_command
    assert "--installServer" in server_obj.execution_command
    handler.controller.servers.update_server.assert_called_once_with(server_obj)


def test_install_loader_success_sets_import_lock():
    handler = _make_install_loader_handler()
    with patch("app.classes.web.routes.api.crafty.modpack.index.ServersController") as MockSC:
        handler.post()
    MockSC.set_import.assert_called_once_with("abc-123")
