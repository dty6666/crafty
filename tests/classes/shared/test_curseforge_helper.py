import io
import json
import zipfile
from pathlib import Path
from unittest.mock import MagicMock as Mock, patch

import pytest

from app.classes.shared.curseforge_helper import CurseForgeError, CurseForgeHelper


# ---------------------------------------------------------------------------
# parse_input
# ---------------------------------------------------------------------------

def test_parse_input_numeric_returns_mod_id():
    cf = CurseForgeHelper()
    kind, value = cf.parse_input("12345")
    assert kind == "mod_id"
    assert value == "12345"


def test_parse_input_url_extracts_slug():
    cf = CurseForgeHelper()
    kind, value = cf.parse_input("https://www.curseforge.com/minecraft/modpacks/all-the-mods-10")
    assert kind == "slug"
    assert value == "all-the-mods-10"


def test_parse_input_url_trailing_slash_extracts_slug():
    cf = CurseForgeHelper()
    kind, value = cf.parse_input("https://www.curseforge.com/minecraft/modpacks/all-the-mods-10/")
    assert kind == "slug"
    assert value == "all-the-mods-10"


def test_parse_input_plain_string_returns_slug():
    cf = CurseForgeHelper()
    kind, value = cf.parse_input("all-the-mods-10")
    assert kind == "slug"
    assert value == "all-the-mods-10"


def test_parse_input_strips_whitespace():
    cf = CurseForgeHelper()
    kind, value = cf.parse_input("  all-the-mods-10  ")
    assert kind == "slug"
    assert value == "all-the-mods-10"


# ---------------------------------------------------------------------------
# search_or_get_mod
# ---------------------------------------------------------------------------

def test_search_or_get_mod_by_id_calls_mods_endpoint():
    cf = CurseForgeHelper()
    mock_mod = {"id": 12345, "name": "All The Mods 10", "slug": "all-the-mods-10"}
    cf._api_get = Mock(return_value={"data": mock_mod})

    result = cf.search_or_get_mod("12345", "key")

    cf._api_get.assert_called_once_with("/mods/12345", "key")
    assert result == mock_mod


def test_search_or_get_mod_by_slug_calls_search_endpoint():
    cf = CurseForgeHelper()
    mock_mod = {"id": 12345, "name": "All The Mods 10", "slug": "all-the-mods-10"}
    cf._api_get = Mock(return_value={"data": [mock_mod]})

    result = cf.search_or_get_mod("all-the-mods-10", "key")

    call_path = cf._api_get.call_args[0][0]
    assert call_path.startswith("/mods/search")
    assert "slug=all-the-mods-10" in call_path
    assert result == mock_mod


def test_search_or_get_mod_not_found_raises():
    cf = CurseForgeHelper()
    cf._api_get = Mock(return_value={"data": []})

    with pytest.raises(CurseForgeError) as exc_info:
        cf.search_or_get_mod("unknown-pack", "key")

    assert exc_info.value.error_code == "CF_MODPACK_NOT_FOUND"


# ---------------------------------------------------------------------------
# get_server_pack_file
# ---------------------------------------------------------------------------

def test_get_server_pack_file_follows_server_pack_file_id():
    cf = CurseForgeHelper()
    client_files = [
        {"id": 100, "isServerPack": False, "serverPackFileId": 200,
         "displayName": "v1.2", "gameVersions": ["1.21.1"]},
    ]
    server_pack = {"id": 200, "displayName": "v1.2-server", "gameVersions": ["1.21.1"],
                   "fileLength": 500_000_000, "downloadUrl": "https://edge.forgecdn.net/200.zip"}

    def fake_api_get(path, key):
        if "/files/200" in path:
            return {"data": server_pack}
        return {"data": client_files}

    cf._api_get = Mock(side_effect=fake_api_get)

    result = cf.get_server_pack_file(12345, "key")

    assert result["id"] == 200


def test_get_server_pack_file_falls_back_to_is_server_pack_flag():
    cf = CurseForgeHelper()
    # First call: client files with no serverPackFileId
    # Second call: isServerPack=true returns a file
    standalone = {"id": 300, "displayName": "v1.2-server", "gameVersions": ["1.21.1"]}

    def fake_api_get(path, key):
        if "isServerPack" in path:
            return {"data": [standalone]}
        return {"data": [{"id": 100, "isServerPack": False}]}  # no serverPackFileId

    cf._api_get = Mock(side_effect=fake_api_get)

    result = cf.get_server_pack_file(12345, "key")

    assert result["id"] == 300


def test_get_server_pack_file_no_results_raises():
    cf = CurseForgeHelper()
    cf._api_get = Mock(return_value={"data": []})

    with pytest.raises(CurseForgeError) as exc_info:
        cf.get_server_pack_file(12345, "key")

    assert exc_info.value.error_code == "CF_NO_SERVER_PACK"


# ---------------------------------------------------------------------------
# get_download_url
# ---------------------------------------------------------------------------

def test_get_download_url_returns_url():
    cf = CurseForgeHelper()
    cf._api_get = Mock(return_value={"data": "https://edge.forgecdn.net/files/999/file.zip"})

    url = cf.get_download_url(12345, 999, "key")

    assert url == "https://edge.forgecdn.net/files/999/file.zip"


def test_get_download_url_403_raises_cf_download_restricted():
    """A 403 on the download-url endpoint means author-restricted, not a bad key."""
    cf = CurseForgeHelper()
    cf._api_get = Mock(side_effect=CurseForgeError("CF_INVALID_API_KEY", "forbidden"))

    with pytest.raises(CurseForgeError) as exc_info:
        cf.get_download_url(12345, 999, "valid-key")

    assert exc_info.value.error_code == "CF_DOWNLOAD_RESTRICTED"


# ---------------------------------------------------------------------------
# detect_launch_info — JAR detection
# ---------------------------------------------------------------------------

def _make_zip(tmp_path, filenames):
    """Helper: create a ZIP at tmp_path/test.zip containing empty entries."""
    zpath = tmp_path / "test.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        for name in filenames:
            zf.writestr(name, "")
    return str(zpath)


def test_detect_launch_info_serverpackcreator_uses_server_jar(tmp_path, monkeypatch):
    monkeypatch.setattr("app.classes.shared.curseforge_helper.sys.platform", "linux")
    zpath = _make_zip(tmp_path, ["start.sh", "start.bat", "variables.txt", "server.properties"])
    cf = CurseForgeHelper()
    result = cf.detect_launch_info(zpath)
    assert result["jarfile"] == "server.jar"
    assert result["launch_script"] == "start.sh"


def test_detect_launch_info_variables_txt_without_script_does_not_trigger(tmp_path):
    zpath = _make_zip(tmp_path, ["variables.txt", "server.jar"])
    cf = CurseForgeHelper()
    result = cf.detect_launch_info(zpath)
    # no launch script found, so ServerPackCreator shortcut must not fire
    assert result["launch_script"] == ""
    assert result["jarfile"] == "server.jar"  # still found via plain server.jar rule


def test_detect_launch_info_fabric_jar(tmp_path):
    zpath = _make_zip(tmp_path, ["fabric-server-launch.jar", "start.sh"])
    cf = CurseForgeHelper()
    result = cf.detect_launch_info(zpath)
    assert result["jarfile"] == "fabric-server-launch.jar"
    assert result["launch_script"] == "start.sh"


def test_detect_launch_info_forge_installer(tmp_path):
    zpath = _make_zip(tmp_path, ["forge-1.21.1-51.0.0-installer.jar", "start.bat"])
    cf = CurseForgeHelper()
    result = cf.detect_launch_info(zpath)
    assert result["jarfile"] == "forge-1.21.1-51.0.0-installer.jar"
    assert result["launch_script"] == "start.bat"


def test_detect_launch_info_plain_server_jar(tmp_path):
    zpath = _make_zip(tmp_path, ["server.jar"])
    cf = CurseForgeHelper()
    result = cf.detect_launch_info(zpath)
    assert result["jarfile"] == "server.jar"


def test_detect_launch_info_minecraft_server_jar(tmp_path):
    zpath = _make_zip(tmp_path, ["minecraft_server.1.21.1.jar"])
    cf = CurseForgeHelper()
    result = cf.detect_launch_info(zpath)
    assert result["jarfile"] == "minecraft_server.1.21.1.jar"


def test_detect_launch_info_fabric_preferred_over_forge(tmp_path):
    zpath = _make_zip(
        tmp_path,
        ["fabric-server-launch.jar", "forge-1.21-51.0.0-installer.jar"],
    )
    cf = CurseForgeHelper()
    result = cf.detect_launch_info(zpath)
    assert result["jarfile"] == "fabric-server-launch.jar"


def test_detect_launch_info_no_jar_returns_empty_string(tmp_path):
    zpath = _make_zip(tmp_path, ["README.txt", "config/settings.json"])
    cf = CurseForgeHelper()
    result = cf.detect_launch_info(zpath)
    assert result["jarfile"] == ""
    assert result["launch_script"] == ""


def test_detect_launch_info_nested_jar_found(tmp_path):
    zpath = _make_zip(tmp_path, ["subdir/fabric-server-launch.jar"])
    cf = CurseForgeHelper()
    result = cf.detect_launch_info(zpath)
    assert result["jarfile"] == "fabric-server-launch.jar"


def test_detect_launch_info_linux_prefers_sh_over_bat(tmp_path, monkeypatch):
    monkeypatch.setattr("app.classes.shared.curseforge_helper.sys.platform", "linux")
    zpath = _make_zip(tmp_path, ["server.jar", "start.sh", "start.bat"])
    cf = CurseForgeHelper()
    result = cf.detect_launch_info(zpath)
    assert result["launch_script"] == "start.sh"


def test_detect_launch_info_windows_prefers_bat_over_sh(tmp_path, monkeypatch):
    monkeypatch.setattr("app.classes.shared.curseforge_helper.sys.platform", "win32")
    zpath = _make_zip(tmp_path, ["server.jar", "start.sh", "start.bat"])
    cf = CurseForgeHelper()
    result = cf.detect_launch_info(zpath)
    assert result["launch_script"] == "start.bat"


def test_detect_launch_info_linux_falls_back_to_bat_when_no_sh(tmp_path, monkeypatch):
    monkeypatch.setattr("app.classes.shared.curseforge_helper.sys.platform", "linux")
    zpath = _make_zip(tmp_path, ["server.jar", "start.bat"])
    cf = CurseForgeHelper()
    result = cf.detect_launch_info(zpath)
    assert result["launch_script"] == "start.bat"


def test_detect_launch_info_server_start_sh_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr("app.classes.shared.curseforge_helper.sys.platform", "linux")
    zpath = _make_zip(tmp_path, ["server.jar", "ServerStart.sh"])
    cf = CurseForgeHelper()
    result = cf.detect_launch_info(zpath)
    assert result["launch_script"] == "ServerStart.sh"


# ---------------------------------------------------------------------------
# detect_launch_info — is_installer flag
# ---------------------------------------------------------------------------

def test_detect_launch_info_forge_installer_sets_is_installer(tmp_path):
    zpath = _make_zip(tmp_path, ["forge-1.20.1-47.2.0-installer.jar"])
    result = CurseForgeHelper().detect_launch_info(zpath)
    assert result["is_installer"] is True
    assert result["jarfile"] == "forge-1.20.1-47.2.0-installer.jar"


def test_detect_launch_info_neoforge_installer_sets_is_installer(tmp_path):
    zpath = _make_zip(tmp_path, ["neoforge-21.1.0-installer.jar"])
    result = CurseForgeHelper().detect_launch_info(zpath)
    assert result["is_installer"] is True


def test_detect_launch_info_fabric_jar_is_not_installer(tmp_path):
    zpath = _make_zip(tmp_path, ["fabric-server-launch.jar"])
    result = CurseForgeHelper().detect_launch_info(zpath)
    assert result["is_installer"] is False


def test_detect_launch_info_plain_server_jar_is_not_installer(tmp_path):
    zpath = _make_zip(tmp_path, ["server.jar"])
    result = CurseForgeHelper().detect_launch_info(zpath)
    assert result["is_installer"] is False


def test_detect_launch_info_serverpackcreator_is_not_installer(tmp_path, monkeypatch):
    monkeypatch.setattr("app.classes.shared.curseforge_helper.sys.platform", "linux")
    zpath = _make_zip(tmp_path, ["start.sh", "variables.txt"])
    result = CurseForgeHelper().detect_launch_info(zpath)
    assert result["is_installer"] is False


# ---------------------------------------------------------------------------
# detect_launch_info — jar_candidates list
# ---------------------------------------------------------------------------

def test_detect_launch_info_jar_candidates_populated(tmp_path):
    zpath = _make_zip(tmp_path, ["server.jar", "forge-1.20.1-47.2.0-installer.jar", "README.txt"])
    result = CurseForgeHelper().detect_launch_info(zpath)
    assert set(result["jar_candidates"]) == {"server.jar", "forge-1.20.1-47.2.0-installer.jar"}


def test_detect_launch_info_jar_candidates_fabric_first(tmp_path):
    zpath = _make_zip(tmp_path, [
        "forge-1.20.1-installer.jar", "fabric-server-launch.jar", "server.jar"
    ])
    candidates = CurseForgeHelper().detect_launch_info(zpath)["jar_candidates"]
    assert candidates[0] == "fabric-server-launch.jar"


def test_detect_launch_info_jar_candidates_empty_when_no_jars(tmp_path):
    zpath = _make_zip(tmp_path, ["start.sh", "config/settings.toml"])
    result = CurseForgeHelper().detect_launch_info(zpath)
    assert result["jar_candidates"] == []


def test_detect_launch_info_jar_candidates_excludes_non_jar(tmp_path):
    zpath = _make_zip(tmp_path, ["server.jar", "server.log", "mods/mod.jar"])
    candidates = CurseForgeHelper().detect_launch_info(zpath)["jar_candidates"]
    assert "server.log" not in candidates
    assert "server.jar" in candidates
    # mod.jar lives in mods/ subdirectory — must NOT appear in root candidates
    assert "mod.jar" not in candidates


def test_detect_launch_info_jar_candidates_root_only(tmp_path):
    zpath = _make_zip(tmp_path, [
        "forge-1.20.1-installer.jar",   # root — should appear
        "mods/forge-api-1.0.jar",        # mods dir — must be excluded
        "mods/fabric-api-0.9.jar",       # mods dir — must be excluded
        "libraries/asm-9.jar",           # nested — must be excluded
    ])
    candidates = CurseForgeHelper().detect_launch_info(zpath)["jar_candidates"]
    assert candidates == ["forge-1.20.1-installer.jar"]


# ---------------------------------------------------------------------------
# detect_launch_info — script_candidates list
# ---------------------------------------------------------------------------

def test_detect_launch_info_script_candidates_populated(tmp_path, monkeypatch):
    monkeypatch.setattr("app.classes.shared.curseforge_helper.sys.platform", "linux")
    zpath = _make_zip(tmp_path, ["start.sh", "run.sh", "start.bat", "server.jar"])
    candidates = CurseForgeHelper().detect_launch_info(zpath)["script_candidates"]
    # start.sh and run.sh should both be present
    assert "start.sh" in candidates
    assert "run.sh" in candidates


def test_detect_launch_info_script_candidates_priority_order(tmp_path, monkeypatch):
    monkeypatch.setattr("app.classes.shared.curseforge_helper.sys.platform", "linux")
    zpath = _make_zip(tmp_path, ["run.sh", "start.sh"])
    candidates = CurseForgeHelper().detect_launch_info(zpath)["script_candidates"]
    # start.sh ranks above run.sh on Linux
    assert candidates.index("start.sh") < candidates.index("run.sh")


def test_detect_launch_info_script_candidates_empty_when_no_scripts(tmp_path):
    zpath = _make_zip(tmp_path, ["server.jar", "eula.txt"])
    result = CurseForgeHelper().detect_launch_info(zpath)
    assert result["script_candidates"] == []


# ---------------------------------------------------------------------------
# _get_jar_candidates — static helper
# ---------------------------------------------------------------------------

def test_get_jar_candidates_priority_fabric_before_forge(tmp_path):
    basenames = ["forge-1.20.1-installer.jar", "fabric-server-launch.jar", "server.jar"]
    candidates = CurseForgeHelper._get_jar_candidates(basenames)
    assert candidates[0] == "fabric-server-launch.jar"


def test_get_jar_candidates_priority_forge_installer_before_plain_forge(tmp_path):
    basenames = ["forge-1.20.1.jar", "forge-1.20.1-installer.jar"]
    candidates = CurseForgeHelper._get_jar_candidates(basenames)
    assert candidates[0] == "forge-1.20.1-installer.jar"


def test_get_jar_candidates_returns_empty_for_no_jars():
    assert CurseForgeHelper._get_jar_candidates(["start.sh", "README.txt"]) == []


def test_get_jar_candidates_unknown_jars_sorted_last():
    basenames = ["somemod.jar", "fabric-server-launch.jar"]
    candidates = CurseForgeHelper._get_jar_candidates(basenames)
    assert candidates[0] == "fabric-server-launch.jar"
    assert candidates[-1] == "somemod.jar"


# ---------------------------------------------------------------------------
# _api_get — HTTP error mapping
# ---------------------------------------------------------------------------

import urllib.error


def _http_error(code):
    err = urllib.error.HTTPError(url="", code=code, msg="", hdrs=None, fp=None)
    return err


def test_api_get_403_raises_cf_invalid_api_key():
    cf = CurseForgeHelper()
    with patch("urllib.request.urlopen", side_effect=_http_error(403)):
        with pytest.raises(CurseForgeError) as exc_info:
            cf._api_get("/mods/1", "bad-key")
    assert exc_info.value.error_code == "CF_INVALID_API_KEY"


def test_api_get_429_raises_cf_rate_limited():
    cf = CurseForgeHelper()
    with patch("urllib.request.urlopen", side_effect=_http_error(429)):
        with pytest.raises(CurseForgeError) as exc_info:
            cf._api_get("/mods/1", "key")
    assert exc_info.value.error_code == "CF_RATE_LIMITED"


def test_api_get_404_raises_cf_modpack_not_found():
    cf = CurseForgeHelper()
    with patch("urllib.request.urlopen", side_effect=_http_error(404)):
        with pytest.raises(CurseForgeError) as exc_info:
            cf._api_get("/mods/1", "key")
    assert exc_info.value.error_code == "CF_MODPACK_NOT_FOUND"


def test_api_get_network_error_raises_cf_api_error():
    cf = CurseForgeHelper()
    import urllib.error as ue
    with patch("urllib.request.urlopen", side_effect=ue.URLError("connection refused")):
        with pytest.raises(CurseForgeError) as exc_info:
            cf._api_get("/mods/1", "key")
    assert exc_info.value.error_code == "CF_API_ERROR"


# ---------------------------------------------------------------------------
# get_mod_loader — loader detection from file metadata
# ---------------------------------------------------------------------------

def test_get_mod_loader_forge_by_enum():
    file = {"modLoaderType": 1, "gameVersions": ["1.21.1"]}
    result = CurseForgeHelper.get_mod_loader(file)
    assert result == {"type": "forge-installer", "display_name": "Forge"}


def test_get_mod_loader_fabric_by_enum():
    file = {"modLoaderType": 4, "gameVersions": []}
    result = CurseForgeHelper.get_mod_loader(file)
    assert result == {"type": "fabric", "display_name": "Fabric"}


def test_get_mod_loader_quilt_by_enum():
    file = {"modLoaderType": 5, "gameVersions": []}
    result = CurseForgeHelper.get_mod_loader(file)
    assert result == {"type": "quilt", "display_name": "Quilt"}


def test_get_mod_loader_neoforge_by_enum():
    file = {"modLoaderType": 6, "gameVersions": []}
    result = CurseForgeHelper.get_mod_loader(file)
    assert result == {"type": "neoforge-installer", "display_name": "NeoForge"}


def test_get_mod_loader_enum_zero_falls_back_to_game_versions():
    file = {"modLoaderType": 0, "gameVersions": ["1.20.1", "Forge"]}
    result = CurseForgeHelper.get_mod_loader(file)
    assert result == {"type": "forge-installer", "display_name": "Forge"}


def test_get_mod_loader_missing_enum_falls_back_to_game_versions():
    file = {"gameVersions": ["1.20.1", "NeoForge"]}
    result = CurseForgeHelper.get_mod_loader(file)
    assert result == {"type": "neoforge-installer", "display_name": "NeoForge"}


def test_get_mod_loader_game_versions_case_insensitive():
    file = {"modLoaderType": 0, "gameVersions": ["1.20.1", "FABRIC"]}
    result = CurseForgeHelper.get_mod_loader(file)
    assert result == {"type": "fabric", "display_name": "Fabric"}


def test_get_mod_loader_returns_none_for_unknown_enum():
    file = {"modLoaderType": 99, "gameVersions": []}
    result = CurseForgeHelper.get_mod_loader(file)
    assert result is None


def test_get_mod_loader_returns_none_when_no_loader_info():
    file = {"modLoaderType": 0, "gameVersions": ["1.20.1", "Java 21"]}
    result = CurseForgeHelper.get_mod_loader(file)
    assert result is None


def test_get_mod_loader_returns_independent_copy():
    """Modifying the returned dict does not alter the class-level map."""
    file = {"modLoaderType": 1}
    result = CurseForgeHelper.get_mod_loader(file)
    result["type"] = "mutated"
    again = CurseForgeHelper.get_mod_loader(file)
    assert again["type"] == "forge-installer"


def test_get_server_pack_file_includes_detected_loader():
    """get_server_pack_file should embed detected_loader in the returned dict."""
    cf = CurseForgeHelper()
    client_files = [{"id": 100, "serverPackFileId": 200, "gameVersions": ["1.21.1"]}]
    server_pack = {
        "id": 200, "modLoaderType": 1,
        "displayName": "v1.2-server", "gameVersions": ["1.21.1", "Forge"],
        "fileLength": 100, "downloadUrl": "https://edge.forgecdn.net/200.zip",
    }

    def fake_api_get(path, key):
        if "/files/200" in path:
            return {"data": server_pack}
        return {"data": client_files}

    cf._api_get = Mock(side_effect=fake_api_get)
    result = cf.get_server_pack_file(12345, "key")
    assert result["detected_loader"] == {"type": "forge-installer", "display_name": "Forge"}


def test_get_server_pack_file_strategy1_falls_back_to_client_file_for_loader():
    """When the server pack file has no loader info, Strategy 1 falls back to
    the client file that referenced it (which reliably has modLoaderType set)."""
    cf = CurseForgeHelper()
    # Client file has modLoaderType=1 (Forge); server pack file has none
    client_files = [{"id": 100, "serverPackFileId": 200,
                     "modLoaderType": 1, "gameVersions": ["1.20.1"]}]
    server_pack = {
        "id": 200, "modLoaderType": 0, "gameVersions": ["1.20.1"],
        "fileLength": 100, "downloadUrl": "https://edge.forgecdn.net/200.zip",
    }

    def fake_api_get(path, key):
        if "/files/200" in path:
            return {"data": server_pack}
        return {"data": client_files}

    cf._api_get = Mock(side_effect=fake_api_get)
    result = cf.get_server_pack_file(12345, "key")
    assert result["detected_loader"] == {"type": "forge-installer", "display_name": "Forge"}


def test_get_server_pack_file_strategy2_falls_back_to_client_files_for_loader():
    """RLCraft-style packs: standalone server pack file has no loader metadata;
    Strategy 2 should fall back to the client files fetched during Strategy 1."""
    cf = CurseForgeHelper()
    # Client files: Forge modpack, no serverPackFileId
    client_files = [{"id": 100, "modLoaderType": 0,
                     "gameVersions": ["1.12.2", "Forge"]}]
    # Standalone server pack: no loader info at all
    server_pack_files = [{"id": 300, "modLoaderType": 0, "gameVersions": ["1.12.2"],
                          "fileLength": 100,
                          "downloadUrl": "https://edge.forgecdn.net/300.zip"}]

    def fake_api_get(path, key):
        if "isServerPack" in path:
            return {"data": server_pack_files}
        return {"data": client_files}

    cf._api_get = Mock(side_effect=fake_api_get)
    result = cf.get_server_pack_file(285109, "key")  # 285109 = RLCraft mod ID
    assert result["id"] == 300
    assert result["detected_loader"] == {"type": "forge-installer", "display_name": "Forge"}
