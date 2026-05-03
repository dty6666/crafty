import json
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import certifi


class CurseForgeError(Exception):
    def __init__(self, error_code: str, message: str = ""):
        self.error_code = error_code
        super().__init__(message or error_code)


class CurseForgeHelper:
    API_BASE = "https://api.curseforge.com/v1"
    MINECRAFT_GAME_ID = 432
    MODPACKS_CLASS_ID = 4471

    _SCRIPT_PRIORITY_LINUX = [
        "start.sh", "run.sh", "ServerStart.sh", "LaunchServer.sh", "launch.sh",
        "start.bat", "run.bat", "ServerStart.bat", "LaunchServer.bat", "launch.bat",
    ]
    _SCRIPT_PRIORITY_WINDOWS = [
        "start.bat", "run.bat", "ServerStart.bat", "LaunchServer.bat", "launch.bat",
        "start.sh", "run.sh", "ServerStart.sh", "LaunchServer.sh", "launch.sh",
    ]

    def parse_input(self, raw: str) -> tuple:
        """
        Returns ("mod_id"|"slug", value).
        Numeric strings are treated as direct mod IDs.
        Strings containing curseforge.com have their slug extracted from the URL path.
        Everything else is treated as a slug.
        """
        raw = raw.strip()
        if raw.isdigit():
            return ("mod_id", raw)
        if "curseforge.com" in raw:
            path = urllib.parse.urlparse(raw).path
            slug = path.rstrip("/").split("/")[-1]
            return ("slug", slug)
        return ("slug", raw)

    def search_or_get_mod(self, raw: str, api_key: str) -> dict:
        """
        Resolves a raw user string to a full CurseForge mod object.
        Raises CurseForgeError on lookup failure.
        """
        input_type, value = self.parse_input(raw)
        if input_type == "mod_id":
            result = self._api_get(f"/mods/{value}", api_key)
            return result["data"]
        # slug search
        params = urllib.parse.urlencode({
            "gameId": self.MINECRAFT_GAME_ID,
            "classId": self.MODPACKS_CLASS_ID,
            "slug": value,
            "pageSize": 1,
        })
        result = self._api_get(f"/mods/search?{params}", api_key)
        data = result.get("data", [])
        if not data:
            raise CurseForgeError("CF_MODPACK_NOT_FOUND", f"No modpack found for '{raw}'")
        return data[0]

    def get_server_pack_file(self, mod_id: int, api_key: str) -> dict:
        """
        Returns the metadata dict for the latest server pack file.

        Strategy 1 (preferred): get the latest client files and follow the
        serverPackFileId reference — this is how CurseForge links server packs
        to their corresponding client release.

        Strategy 2 (fallback): query files with isServerPack=true directly,
        for mods that upload the server pack as a standalone file.

        Raises CurseForgeError if no server pack can be found either way.
        """
        # Strategy 1: follow serverPackFileId from the latest client files
        params = urllib.parse.urlencode({"pageSize": 5})
        result = self._api_get(f"/mods/{mod_id}/files?{params}", api_key)
        client_files = result.get("data", [])
        for file in client_files:
            sp_file_id = file.get("serverPackFileId")
            if sp_file_id:
                sp = self._api_get(f"/mods/{mod_id}/files/{sp_file_id}", api_key)
                file_data = sp["data"]
                # Server pack files often lack modLoaderType; fall back to the
                # client file that referenced them — it reliably has loader info.
                file_data["detected_loader"] = (
                    self.get_mod_loader(file_data) or self.get_mod_loader(file)
                )
                return file_data

        # Strategy 2: standalone server pack files tagged isServerPack=true
        params = urllib.parse.urlencode({"isServerPack": "true", "pageSize": 5})
        result = self._api_get(f"/mods/{mod_id}/files?{params}", api_key)
        data = result.get("data", [])
        if data:
            file_data = data[0]
            # Server pack files often lack loader metadata; scan the client files
            # (already fetched above) as a free fallback.
            detected = self.get_mod_loader(file_data)
            if not detected:
                for cf in client_files:
                    detected = self.get_mod_loader(cf)
                    if detected:
                        break
            file_data["detected_loader"] = detected
            return file_data

        raise CurseForgeError(
            "CF_NO_SERVER_PACK",
            "This modpack has no server pack available on CurseForge",
        )

    def get_download_url(self, mod_id: int, file_id: int, api_key: str) -> str:
        """Returns the CDN download URL for a specific file."""
        try:
            result = self._api_get(f"/mods/{mod_id}/files/{file_id}/download-url", api_key)
        except CurseForgeError as e:
            if e.error_code == "CF_INVALID_API_KEY":
                # 403 on the download-url endpoint means the mod author has opted out
                # of third-party API distribution — unrelated to the API key validity.
                raise CurseForgeError(
                    "CF_DOWNLOAD_RESTRICTED",
                    "This modpack's author has disabled API-based downloads. "
                    "Download the server pack manually from CurseForge and use "
                    "the 'Import ZIP' option instead.",
                )
            raise
        return result["data"]

    def detect_launch_info(self, zip_path: str) -> dict:
        """
        Inspects ZIP namelist only (no extraction) to detect the launch script
        and server JAR. Returns:
          jarfile: best auto-selected JAR (empty string if none found)
          launch_script: best auto-selected script (empty string if none found)
          jar_candidates: all JARs in the ZIP, sorted by server-likelihood
          script_candidates: all launch scripts found, priority-sorted
          is_installer: True when jarfile is a Forge/NeoForge -installer.jar
        """
        result = {
            "jarfile": "",
            "launch_script": "",
            "jar_candidates": [],
            "script_candidates": [],
            "is_installer": False,
        }

        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()

        # Work with basenames so we match regardless of directory depth
        basenames = [Path(n).name for n in names if not n.endswith("/")]

        # Root-level files only — no subdirectory component (used for jar_candidates
        # so that mod JARs in mods/ do not appear in the selection list)
        root_basenames = [Path(n).name for n in names if not n.endswith("/") and "/" not in n]

        # --- Launch script detection (unchanged logic) ---
        script_priority = (
            self._SCRIPT_PRIORITY_WINDOWS
            if sys.platform == "win32"
            else self._SCRIPT_PRIORITY_LINUX
        )
        for script in script_priority:
            if script in basenames:
                result["launch_script"] = script
                break

        # Build script_candidates: known priority scripts first, then any other sh/bat
        seen_scripts: set = set()
        all_scripts = []
        for script in script_priority:
            if script in basenames and script not in seen_scripts:
                all_scripts.append(script)
                seen_scripts.add(script)
        for name in sorted(basenames):
            if (name.endswith(".sh") or name.endswith(".bat")) and name not in seen_scripts:
                all_scripts.append(name)
                seen_scripts.add(name)
        result["script_candidates"] = all_scripts

        # Only root-level JARs as candidates — avoids showing hundreds of mod JARs from mods/
        result["jar_candidates"] = self._get_jar_candidates(root_basenames)

        # --- Best JAR selection (same priority logic as before) ---
        # 0. ServerPackCreator packs: variables.txt + launch script means
        #    server.jar is downloaded at first run by the start script
        if "variables.txt" in basenames and result["launch_script"]:
            result["jarfile"] = "server.jar"
            return result

        # 1. Fabric
        if "fabric-server-launch.jar" in basenames:
            result["jarfile"] = "fabric-server-launch.jar"
            return result

        # 2. Quilt
        if "quilt-server-launch.jar" in basenames:
            result["jarfile"] = "quilt-server-launch.jar"
            return result

        # 3. Forge installer
        forge = [n for n in basenames if n.startswith("forge-") and n.endswith("-installer.jar")]
        if forge:
            result["jarfile"] = sorted(forge)[-1]
            result["is_installer"] = True
            return result

        # 4. NeoForge installer
        neoforge = [n for n in basenames if n.startswith("neoforge-") and n.endswith("-installer.jar")]
        if neoforge:
            result["jarfile"] = sorted(neoforge)[-1]
            result["is_installer"] = True
            return result

        # 5. Plain server.jar
        if "server.jar" in basenames:
            result["jarfile"] = "server.jar"
            return result

        # 6. minecraft_server*.jar
        mc = [n for n in basenames if n.startswith("minecraft_server") and n.endswith(".jar")]
        if mc:
            result["jarfile"] = mc[0]
            return result

        # 7. Any forge jar (older packs without -installer suffix)
        forge_any = [n for n in basenames if n.startswith("forge-") and n.endswith(".jar")]
        if forge_any:
            result["jarfile"] = sorted(forge_any)[-1]
            return result

        # 8. Any neoforge jar
        neoforge_any = [n for n in basenames if n.startswith("neoforge-") and n.endswith(".jar")]
        if neoforge_any:
            result["jarfile"] = sorted(neoforge_any)[-1]
            return result

        return result

    # modLoaderType enum values from the CurseForge API
    _MOD_LOADER_TYPE_MAP = {
        1: {"type": "forge-installer",    "display_name": "Forge"},
        4: {"type": "fabric",             "display_name": "Fabric"},
        5: {"type": "quilt",              "display_name": "Quilt"},
        6: {"type": "neoforge-installer", "display_name": "NeoForge"},
    }
    # gameVersions string fallback when modLoaderType is absent or 0
    _GAME_VERSION_LOADER_MAP = {
        "forge":    {"type": "forge-installer",    "display_name": "Forge"},
        "fabric":   {"type": "fabric",             "display_name": "Fabric"},
        "quilt":    {"type": "quilt",              "display_name": "Quilt"},
        "neoforge": {"type": "neoforge-installer", "display_name": "NeoForge"},
    }

    @staticmethod
    def get_mod_loader(file: dict) -> dict | None:
        """
        Infers the required mod loader from a CurseForge file object.

        Returns {"type": "forge-installer", "display_name": "Forge"} or None
        when the loader cannot be determined.  The returned type matches the
        key names used in Crafty's big_bucket manifest (forge-installer,
        neoforge-installer, fabric, quilt).
        """
        # Primary: modLoaderType enum (most reliable)
        loader_type_id = file.get("modLoaderType", 0)
        if loader_type_id in CurseForgeHelper._MOD_LOADER_TYPE_MAP:
            return dict(CurseForgeHelper._MOD_LOADER_TYPE_MAP[loader_type_id])

        # Fallback: scan gameVersions strings (e.g. ["1.20.1", "Forge"])
        for version_str in file.get("gameVersions", []):
            key = version_str.lower()
            if key in CurseForgeHelper._GAME_VERSION_LOADER_MAP:
                return dict(CurseForgeHelper._GAME_VERSION_LOADER_MAP[key])

        return None

    @staticmethod
    def _get_jar_candidates(basenames: list) -> list:
        """All JARs from the ZIP sorted by most-likely-to-be-the-server JAR."""
        def _priority(name):
            if name == "fabric-server-launch.jar":
                return 0
            if name == "quilt-server-launch.jar":
                return 1
            if name.startswith("forge-") and name.endswith("-installer.jar"):
                return 2
            if name.startswith("neoforge-") and name.endswith("-installer.jar"):
                return 3
            if name == "server.jar":
                return 4
            if name.startswith("minecraft_server"):
                return 5
            if name.startswith("forge-"):
                return 6
            if name.startswith("neoforge-"):
                return 7
            return 8

        jars = [n for n in basenames if n.endswith(".jar")]
        return sorted(jars, key=lambda n: (_priority(n), n))

    def _api_get(self, path: str, api_key: str) -> dict:
        url = f"{self.API_BASE}{path}"
        req = urllib.request.Request(url, headers={"x-api-key": api_key})
        ctx = ssl.create_default_context(cafile=certifi.where())
        try:
            with urllib.request.urlopen(req, context=ctx, timeout=10) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            if e.code == 403:
                raise CurseForgeError("CF_INVALID_API_KEY", "CurseForge API key is invalid or expired")
            if e.code == 429:
                raise CurseForgeError("CF_RATE_LIMITED", "CurseForge API rate limit exceeded")
            if e.code == 404:
                raise CurseForgeError("CF_MODPACK_NOT_FOUND", "Modpack not found on CurseForge")
            raise CurseForgeError("CF_API_ERROR", f"CurseForge API error {e.code}")
        except urllib.error.URLError as e:
            raise CurseForgeError("CF_API_ERROR", f"Network error contacting CurseForge: {e.reason}")
