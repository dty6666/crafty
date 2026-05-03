"""
Security-focused tests for the modpack import feature.

Covers: CDN allowlist, path traversal guard, disk-space enforcement,
and archive validation.
"""
import json
import zipfile
from pathlib import Path
from unittest.mock import MagicMock as Mock, patch

import pytest
import app.classes.web.routes.api.crafty.modpack.index as _modpack_mod


@pytest.fixture(autouse=True)
def _clear_active_downloads():
    _modpack_mod._active_downloads.clear()
    yield
    _modpack_mod._active_downloads.clear()

from app.classes.helpers.helpers import Helpers
from app.classes.models.crafty_permissions import EnumPermissionsCrafty
from app.classes.shared.curseforge_helper import CurseForgeHelper
from app.classes.web.routes.api.crafty.modpack.index import (
    ApiCraftyModpackFetchHandler,
    is_allowed_cdn_url,
)


# ---------------------------------------------------------------------------
# CDN allowlist — is_allowed_cdn_url
# ---------------------------------------------------------------------------

ALLOWED_URLS = [
    "https://edge.forgecdn.net/files/4826/40/ATM10-Server-1.2.0.zip",
    "https://mediafilez.forgecdn.net/files/123/file.zip",
    "https://media.forgecdn.net/files/456/something.zip",
    "https://cdn.curseforge.com/files/789/modpack.zip",
]

BLOCKED_URLS = [
    "https://evil.example.com/malware.zip",
    "http://edge.forgecdn.net/files/123/file.zip",  # HTTP not HTTPS
    "https://notedge.forgecdn.net/files/123/file.zip",
    "https://forgecdn.net/files/123/file.zip",  # missing subdomain
    "https://cdn.curseforge.com.evil.com/files/789/modpack.zip",
    "ftp://edge.forgecdn.net/files/123/file.zip",
]


@pytest.mark.parametrize("url", ALLOWED_URLS)
def test_is_allowed_cdn_url_permits_valid_urls(url):
    assert is_allowed_cdn_url(url) is True


@pytest.mark.parametrize("url", BLOCKED_URLS)
def test_is_allowed_cdn_url_blocks_invalid_urls(url):
    assert is_allowed_cdn_url(url) is False


def test_is_allowed_cdn_url_empty_string_blocked():
    assert is_allowed_cdn_url("") is False


# ---------------------------------------------------------------------------
# INVALID_DOWNLOAD_URL returned for non-CDN URL from API
# ---------------------------------------------------------------------------

def _make_handler(tmp_path, body=None, saved_cf_key=""):
    if body is None:
        body = {"modpack_input": "atm10", "api_key": "test-key", "save_key": False}

    auth_data = (
        [],
        [EnumPermissionsCrafty.SERVER_CREATION],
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


def _mod():
    return {"id": 12345, "name": "All The Mods 10", "slug": "all-the-mods-10"}


def _pack(download_url="https://edge.forgecdn.net/files/999/atm10.zip"):
    return {
        "id": 999,
        "fileLength": 500_000_000,
        "displayName": "1.2.0",
        "gameVersions": ["1.21.1"],
        "downloadUrl": download_url,
    }


def test_post_rejects_non_cdn_download_url(tmp_path):
    handler = _make_handler(tmp_path)

    cf = Mock()
    cf.search_or_get_mod = Mock(return_value=_mod())
    cf.get_server_pack_file = Mock(return_value=_pack(download_url="https://evil.example.com/file.zip"))

    with patch("app.classes.web.routes.api.crafty.modpack.index.CurseForgeHelper", return_value=cf):
        handler.post()

    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "INVALID_DOWNLOAD_URL"


def test_post_rejects_http_only_download_url(tmp_path):
    """HTTP (not HTTPS) CDN URLs must be blocked."""
    handler = _make_handler(tmp_path)

    cf = Mock()
    cf.search_or_get_mod = Mock(return_value=_mod())
    cf.get_server_pack_file = Mock(return_value=_pack(download_url="http://edge.forgecdn.net/files/999/file.zip"))

    with patch("app.classes.web.routes.api.crafty.modpack.index.CurseForgeHelper", return_value=cf):
        handler.post()

    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "INVALID_DOWNLOAD_URL"


# ---------------------------------------------------------------------------
# Path traversal — archive_name built from API data, traversal check enforced
# ---------------------------------------------------------------------------

def test_archive_name_built_from_api_slug_and_file_id(tmp_path):
    """Archive filename must be slug-fileid.zip, derived from API — not user input."""
    handler = _make_handler(tmp_path)

    cf = Mock()
    cf.search_or_get_mod = Mock(return_value=_mod())
    cf.get_server_pack_file = Mock(return_value=_pack())

    with patch("app.classes.web.routes.api.crafty.modpack.index.CurseForgeHelper", return_value=cf):
        with patch("shutil.disk_usage") as mock_du:
            mock_du.return_value = Mock(free=10_000_000_000)
            with patch("threading.Thread"):
                handler.post()

    args = handler.finish_json.call_args[0]
    assert args[0] == 200
    archive_name = args[1]["data"]["archive_name"]
    assert archive_name == "all-the-mods-10-999.zip"
    assert "/" not in archive_name
    assert ".." not in archive_name


def test_validate_traversal_rejects_dotdot_in_archive_name(tmp_path):
    """validate_traversal raises ValueError for path-traversal sequences."""
    staging = tmp_path / "import" / "upload"
    staging.mkdir(parents=True)

    with pytest.raises(ValueError):
        Helpers.validate_traversal(staging, Path("../../etc/passwd"))


def test_validate_traversal_rejects_absolute_path(tmp_path):
    staging = tmp_path / "import" / "upload"
    staging.mkdir(parents=True)

    with pytest.raises(ValueError):
        Helpers.validate_traversal(staging, Path("/etc/passwd"))


def test_validate_traversal_allows_child_file(tmp_path):
    staging = tmp_path / "import" / "upload"
    staging.mkdir(parents=True)

    result = Helpers.validate_traversal(staging, Path("all-the-mods-10-999.zip"))
    assert result == (staging / "all-the-mods-10-999.zip").resolve()


# ---------------------------------------------------------------------------
# Disk space check — 2.5× file size required
# ---------------------------------------------------------------------------

def test_post_allows_download_when_disk_space_sufficient(tmp_path):
    handler = _make_handler(tmp_path)

    cf = Mock()
    cf.search_or_get_mod = Mock(return_value=_mod())
    cf.get_server_pack_file = Mock(return_value=_pack())  # fileLength=500MB

    with patch("app.classes.web.routes.api.crafty.modpack.index.CurseForgeHelper", return_value=cf):
        with patch("shutil.disk_usage") as mock_du:
            # 500MB * 2.5 = 1.25GB; give 2GB free
            mock_du.return_value = Mock(free=2_000_000_000)
            with patch("threading.Thread"):
                handler.post()

    args = handler.finish_json.call_args[0]
    assert args[0] == 200


def test_post_rejects_when_disk_space_exactly_insufficient(tmp_path):
    handler = _make_handler(tmp_path)

    cf = Mock()
    cf.search_or_get_mod = Mock(return_value=_mod())
    # fileLength = 1GB; need 2.5GB free
    pack = _pack()
    pack["fileLength"] = 1_000_000_000
    cf.get_server_pack_file = Mock(return_value=pack)

    with patch("app.classes.web.routes.api.crafty.modpack.index.CurseForgeHelper", return_value=cf):
        with patch("shutil.disk_usage") as mock_du:
            mock_du.return_value = Mock(free=2_499_999_999)  # 1 byte short
            handler.post()

    args = handler.finish_json.call_args[0]
    assert args[0] == 400
    assert args[1]["error"] == "INSUFFICIENT_DISK_SPACE"


# ---------------------------------------------------------------------------
# ZIP integrity validation in _run_download
# ---------------------------------------------------------------------------

def test_run_download_rejects_non_zip_file(tmp_path):
    """_run_download must delete the file and broadcast error if the download is not a ZIP."""
    bad_file = tmp_path / "pack-999.zip"

    handler = ApiCraftyModpackFetchHandler.__new__(ApiCraftyModpackFetchHandler)
    handler.helper = Mock()

    ws = Mock()
    with patch("app.classes.web.routes.api.crafty.modpack.index.WebSocketManager", return_value=ws):
        with patch("urllib.request.urlopen") as mock_open:
            content = b"PK not a real zip"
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
    # File must be cleaned up
    assert not bad_file.exists()


def test_run_download_valid_zip_is_not_deleted(tmp_path):
    """A valid ZIP must remain on disk after a successful download."""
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

    assert archive.exists()
