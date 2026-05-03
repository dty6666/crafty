import logging
import os
import re
import shutil
import ssl
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import certifi
import orjson

from app.classes.helpers.helpers import Helpers
from app.classes.models.crafty_permissions import EnumPermissionsCrafty
from app.classes.models.servers import HelperServers
from app.classes.controllers.servers_controller import ServersController
from app.classes.shared.curseforge_helper import CurseForgeError, CurseForgeHelper
from app.classes.shared.websocket_manager import WebSocketManager
from app.classes.web.base_api_handler import BaseApiHandler

logger = logging.getLogger(__name__)

# User IDs with a download currently in flight.
_active_downloads: set = set()

# Per-user download state for polling fallback (survives WebSocket disconnects).
# Keys: user_id  Values: status dict with keys:
#   status: "downloading" | "complete" | "error"
#   percent: int 0-100
#   archive_name, detected_jar, launch_script, jar_candidates,
#   script_candidates, is_installer, error
_download_state: dict = {}

_CDN_PATTERN = re.compile(
    r"^https://(edge|mediafilez|media)\.forgecdn\.net/"
    r"|^https://cdn\.curseforge\.com/"
)


def is_allowed_cdn_url(url: str) -> bool:
    return bool(_CDN_PATTERN.match(url))


class ApiCraftyModpackFetchHandler(BaseApiHandler):
    def post(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return

        _, exec_user_crafty_permissions, _, superuser, exec_user, _ = auth_data

        if EnumPermissionsCrafty.SERVER_CREATION not in exec_user_crafty_permissions:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": "You do not have permission to create servers",
                },
            )

        try:
            data = orjson.loads(self.request.body)
        except Exception:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INVALID_JSON",
                    "error_data": "Request body is not valid JSON",
                },
            )

        user_id = exec_user["user_id"]
        modpack_input = data.get("modpack_input", "").strip()
        api_key_from_body = data.get("api_key", "").strip()
        save_key = bool(data.get("save_key", False))

        # Resolve effective API key: request body overrides saved key
        resolved_key = api_key_from_body or self.helper.get_setting("curseforge_api_key", "")
        if not resolved_key:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "CF_API_KEY_REQUIRED",
                    "error_data": "A CurseForge API key is required. Enter one above or save one in Crafty settings.",
                },
            )

        # Reject duplicate concurrent download for this user
        if user_id in _active_downloads:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "DOWNLOAD_IN_PROGRESS",
                    "error_data": "You already have a modpack download in progress",
                },
            )

        cf = CurseForgeHelper()

        # Resolve modpack slug/id/url → full mod object
        try:
            mod = cf.search_or_get_mod(modpack_input, resolved_key)
        except CurseForgeError as e:
            return self.finish_json(
                400, {"status": "error", "error": e.error_code, "error_data": str(e)}
            )

        mod_id = mod["id"]
        mod_name = mod["name"]
        mod_slug = mod["slug"]

        # Persist key only after a successful API call confirms it works
        if save_key and api_key_from_body:
            self.controller.set_config_json({"curseforge_api_key": api_key_from_body})

        # Get latest server pack file metadata
        try:
            pack_file = cf.get_server_pack_file(mod_id, resolved_key)
        except CurseForgeError as e:
            return self.finish_json(
                400, {"status": "error", "error": e.error_code, "error_data": str(e)}
            )

        file_id = pack_file["id"]
        file_size = pack_file.get("fileLength", 0)
        game_versions = pack_file.get("gameVersions", [])
        minecraft_version = next(
            (v for v in game_versions if "." in v and not v[0].isupper()),
            "",
        )
        mod_version = pack_file.get("displayName", "")

        # Resolve CDN download URL
        try:
            download_url = pack_file.get("downloadUrl") or cf.get_download_url(
                mod_id, file_id, resolved_key
            )
        except CurseForgeError as e:
            return self.finish_json(
                400, {"status": "error", "error": e.error_code, "error_data": str(e)}
            )

        if not is_allowed_cdn_url(download_url):
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INVALID_DOWNLOAD_URL",
                    "error_data": "Download URL is not from an allowed CurseForge CDN",
                },
            )

        archive_name = f"{mod_slug}-{file_id}.zip"
        staging_dir = Path(self.controller.project_root, "import", "upload")
        staging_dir.mkdir(parents=True, exist_ok=True)

        try:
            self.helper.validate_traversal(staging_dir, archive_name)
        except ValueError:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "TRAVERSAL_DETECTED",
                    "error_data": "Archive filename failed path traversal check",
                },
            )

        usage = shutil.disk_usage(staging_dir)
        if usage.free < file_size * 2.5:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INSUFFICIENT_DISK_SPACE",
                    "error_data": (
                        f"Not enough free disk space. "
                        f"Need approximately {file_size * 2.5 / 1_073_741_824:.1f} GB free."
                    ),
                },
            )

        detected_loader = pack_file.get("detected_loader")  # dict or None

        _active_downloads.add(user_id)

        thread = threading.Thread(
            target=self._run_download,
            args=(user_id, download_url, staging_dir, archive_name, file_size, cf,
                  detected_loader),
            daemon=True,
        )
        thread.start()

        return self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "archive_name": archive_name,
                    "mod_name": mod_name,
                    "mod_version": mod_version,
                    "minecraft_version": minecraft_version,
                    "file_size_bytes": file_size,
                    "cf_mod_id": mod_id,
                    "cf_file_id": file_id,
                },
            },
        )

    def _run_download(self, user_id, download_url, staging_dir, archive_name, total_size,
                      cf, detected_loader=None):
        dest_path = Path(staging_dir) / archive_name

        _download_state[user_id] = {
            "status": "downloading",
            "percent": 0,
            "archive_name": archive_name,
            "detected_jar": "",
            "launch_script": "",
            "jar_candidates": [],
            "script_candidates": [],
            "is_installer": False,
            "detected_loader": detected_loader,
            "error": None,
        }

        try:
            # Dev cache: skip download when CRAFTY_DEV_CACHE=1 and a valid ZIP exists
            if (
                os.environ.get("CRAFTY_DEV_CACHE") == "1"
                and dest_path.exists()
                and zipfile.is_zipfile(str(dest_path))
            ):
                logger.info("DEV CACHE: reusing existing archive %s", archive_name)
                _download_state[user_id]["percent"] = 100
                WebSocketManager().broadcast_user(
                    user_id, "modpack_download_progress", {"percent": 100}
                )
                launch_info = cf.detect_launch_info(str(dest_path))
                self._finish_complete(user_id, archive_name, launch_info, detected_loader)
                return

            ctx = ssl.create_default_context(cafile=certifi.where())
            downloaded = 0
            last_percent = -1

            for attempt in range(3):
                try:
                    req = urllib.request.Request(download_url)
                    with urllib.request.urlopen(req, context=ctx, timeout=30) as resp:
                        if total_size == 0:
                            total_size = int(resp.headers.get("Content-Length", 0))
                        with open(dest_path, "wb") as f:
                            while True:
                                chunk = resp.read(1024 * 1024)
                                if not chunk:
                                    break
                                f.write(chunk)
                                downloaded += len(chunk)
                                if total_size > 0:
                                    percent = int(downloaded * 100 / total_size)
                                    if percent != last_percent:
                                        last_percent = percent
                                        _download_state[user_id]["percent"] = percent
                                        WebSocketManager().broadcast_user(
                                            user_id,
                                            "modpack_download_progress",
                                            {"percent": percent},
                                        )
                    break
                except (urllib.error.URLError, OSError) as e:
                    if attempt == 2:
                        raise
                    time.sleep(2**attempt)

            if not zipfile.is_zipfile(str(dest_path)):
                dest_path.unlink(missing_ok=True)
                self._finish_error(user_id, "INVALID_ZIP_FILE")
                return

            launch_info = cf.detect_launch_info(str(dest_path))
            self._finish_complete(user_id, archive_name, launch_info, detected_loader)

        except Exception as e:
            logger.error("Modpack download failed for user %s: %s", user_id, e)
            if dest_path.exists():
                dest_path.unlink(missing_ok=True)
            self._finish_error(user_id, str(e))

        finally:
            _active_downloads.discard(user_id)

    def _finish_complete(self, user_id, archive_name, launch_info, detected_loader=None):
        payload = {
            "archive_name": archive_name,
            "detected_jar": launch_info["jarfile"],
            "launch_script": launch_info["launch_script"],
            "jar_candidates": launch_info["jar_candidates"],
            "script_candidates": launch_info["script_candidates"],
            "is_installer": launch_info["is_installer"],
            "detected_loader": detected_loader,
        }
        WebSocketManager().broadcast_user(user_id, "modpack_download_complete", payload)
        _download_state[user_id] = {
            "status": "complete",
            "percent": 100,
            "error": None,
            **payload,
        }

    def _finish_error(self, user_id, error_msg):
        WebSocketManager().broadcast_user(
            user_id, "modpack_download_error", {"error": error_msg}
        )
        _download_state[user_id] = {"status": "error", "error": error_msg}


class ApiCraftyModpackInstallLoaderHandler(BaseApiHandler):
    """
    POST /api/v2/crafty/modpack/install-loader

    Downloads a mod loader installer (Forge, NeoForge, Fabric, Quilt) into an
    existing server directory, then updates the server's execution command to
    run the installer with --installServer on first start.

    Called immediately after POST /api/v2/servers succeeds (Phase 2b) when the
    imported modpack contained no JARs or scripts of its own.
    """

    def post(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return

        _, exec_user_crafty_permissions, _, _, exec_user, _ = auth_data

        if EnumPermissionsCrafty.SERVER_CREATION not in exec_user_crafty_permissions:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": "You do not have permission to create servers",
                },
            )

        try:
            data = orjson.loads(self.request.body)
        except Exception:
            return self.finish_json(
                400,
                {"status": "error", "error": "INVALID_JSON",
                 "error_data": "Request body is not valid JSON"},
            )

        server_id   = data.get("server_id", "").strip()
        loader_type = data.get("loader_type", "").strip()    # e.g. "forge-installer"
        loader_ver  = data.get("loader_version", "").strip() # e.g. "1.20.1-47.4.18"
        java_sel    = data.get("java_selection", "java") or "java"

        if not server_id or not loader_type or not loader_ver:
            return self.finish_json(
                400,
                {"status": "error", "error": "MISSING_FIELDS",
                 "error_data": "server_id, loader_type, and loader_version are required"},
            )

        # Verify the server exists and belongs to the calling user
        try:
            server_obj = self.controller.servers.get_server_obj(server_id)
        except Exception:
            return self.finish_json(
                404,
                {"status": "error", "error": "SERVER_NOT_FOUND",
                 "error_data": f"Server {server_id} not found"},
            )

        server_dir = server_obj.path

        # Find the JarCache category that contains the requested loader type
        bucket_data = self.controller.big_bucket.get_bucket_data() or {}
        category = next(
            (cat for cat, cat_data in bucket_data.items()
             if loader_type in cat_data.get("types", {})),
            None,
        )
        if category is None:
            return self.finish_json(
                400,
                {"status": "error", "error": "LOADER_NOT_IN_CACHE",
                 "error_data": f"'{loader_type}' not found in Crafty's JAR cache. "
                               "Try refreshing the cache from the New Server page."},
            )

        # Verify the requested version exists
        versions = (
            bucket_data.get(category, {})
            .get("types", {})
            .get(loader_type, {})
            .get("versions", {})
        )
        if loader_ver not in versions:
            return self.finish_json(
                400,
                {"status": "error", "error": "LOADER_VERSION_NOT_FOUND",
                 "error_data": f"Version '{loader_ver}' not found for '{loader_type}'"},
            )

        # Build target path — filename matches Crafty's MODDED_TYPES naming convention
        installer_filename = f"{loader_type}-{loader_ver}.jar"
        target_path = os.path.join(server_dir, installer_filename)

        # Build execution command — always --installServer for installer JARs
        exec_cmd = (
            f"java -Xms1024M -Xmx1024M -jar {installer_filename} --installServer"
        )
        if java_sel != "java":
            updated = self.helper.get_execution_java(java_sel, exec_cmd)
            if updated:
                exec_cmd = updated.strip()

        # Persist the execution command immediately so the server config is correct
        # even if the user navigates away before the download finishes
        server_obj.execution_command = exec_cmd
        self.controller.servers.update_server(server_obj)

        # Set status to "importing" so Crafty blocks server start during download
        ServersController.set_import(server_id)

        # Kick off async download — BigBucket calls finish_import(server_id, True)
        # when done, which re-enables the start button and fires send_start_reload
        self.controller.big_bucket.download_jar(
            category, loader_type, loader_ver, target_path, server_id
        )

        return self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "installer_filename": installer_filename,
                    "execution_command": exec_cmd,
                },
            },
        )


class ApiCraftyModpackStatusHandler(BaseApiHandler):
    def get(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return

        _, _, _, _, exec_user, _ = auth_data
        user_id = exec_user["user_id"]

        state = dict(_download_state.get(user_id, {"status": "idle"}))
        java_versions = [v for v in Helpers.find_java_installs() if v]

        return self.finish_json(
            200,
            {"status": "ok", "data": {**state, "java_versions": java_versions}},
        )
