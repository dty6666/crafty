/**
 * Modpack import wizard — Phase 1 (fetch) + Phase 2 (create server).
 *
 * WebSocket events consumed:
 *   modpack_download_progress  { percent: 0-100 }
 *   modpack_download_complete  { archive_name, detected_jar, launch_script,
 *                                jar_candidates, script_candidates, is_installer,
 *                                detected_loader }
 *   modpack_download_error     { error: <error_code_or_message> }
 *
 * Polling fallback (GET /api/v2/crafty/modpack/status) kicks in every 3 s
 * so that a browser window losing focus — which closes the WebSocket —
 * does not silently stall the flow.  Both paths share the same handlers
 * and a _downloadFinished guard prevents double-processing.
 */

(function () {
  "use strict";

  // ── State accumulated across phases ─────────────────────────────────────
  var _archiveName = "";
  var _detectedJar = "";
  var _launchScript = "";
  var _modName = "";
  var _modVersion = "";
  var _minecraftVersion = "";
  var _cfModId = null;
  var _cfFileId = null;
  var _detectedLoader = null;   // { type, display_name } or null

  // Polling / de-duplication
  var _downloadFinished = false;
  var _pollTimer = null;

  // ── Step element IDs ─────────────────────────────────────────────────────
  var STEPS = [
    "step-lookup",
    "step-serverpack",
    "step-download",
    "step-extract",
    "step-finalize",
  ];

  // ── Step helpers ─────────────────────────────────────────────────────────
  function setStep(id, state) {
    var el = document.getElementById(id);
    if (!el) return;
    el.classList.remove("step-done", "step-active", "step-error", "step-pending");
    el.classList.add("step-" + state);
  }

  function markDone(id)   { setStep(id, "done"); }
  function markActive(id) { setStep(id, "active"); }
  function markError(id)  { setStep(id, "error"); }

  function pendingAll() {
    STEPS.forEach(function (id) { setStep(id, "pending"); });
  }

  // ── Error display ────────────────────────────────────────────────────────
  function showError(msg) {
    var el = document.getElementById("modpack-error");
    if (!el) return;
    el.textContent = msg;
    el.classList.remove("d-none");
  }

  function hideError() {
    var el = document.getElementById("modpack-error");
    if (el) el.classList.add("d-none");
  }

  // ── Progress bar ─────────────────────────────────────────────────────────
  function setProgress(percent) {
    var wrap = document.getElementById("dl-progress-wrap");
    var bar  = document.getElementById("dl-bar");
    if (!wrap || !bar) return;
    wrap.classList.remove("d-none");
    bar.style.width = percent + "%";
    bar.setAttribute("aria-valuenow", percent);
    bar.textContent = percent + "%";
  }

  function showProgressCol() {
    var col = document.getElementById("modpack-progress-col");
    if (col) col.style.display = "block";
  }

  // ── Submit button ────────────────────────────────────────────────────────
  function submitDisable(disabled) {
    var btn = document.getElementById("mp-submit-btn");
    if (btn) btn.disabled = disabled;
  }

  // ── Polling ──────────────────────────────────────────────────────────────
  function startPolling() {
    if (_pollTimer) return;
    _pollTimer = setInterval(function () {
      if (_downloadFinished) {
        stopPolling();
        return;
      }
      fetch("/api/v2/crafty/modpack/status")
        .then(function (r) { return r.json(); })
        .then(function (res) {
          if (res.status !== "ok") return;
          var s = res.data;
          if (s.status === "downloading" && s.percent !== undefined) {
            setProgress(s.percent);
          } else if (s.status === "complete" && !_downloadFinished) {
            _downloadFinished = true;
            stopPolling();
            onDownloadComplete(s);
          } else if (s.status === "error" && !_downloadFinished) {
            _downloadFinished = true;
            stopPolling();
            markError("step-download");
            showError("Download failed: " + (s.error || "Unknown error"));
            submitDisable(false);
          }
        })
        .catch(function () { /* network blip — try again next tick */ });
    }, 3000);
  }

  function stopPolling() {
    if (_pollTimer) {
      clearInterval(_pollTimer);
      _pollTimer = null;
    }
  }

  // ── Loader type → display name map (mirrors backend _MOD_LOADER_TYPE_MAP) ─
  var _LOADER_DISPLAY_NAMES = {
    "forge-installer":    "Forge",
    "neoforge-installer": "NeoForge",
    "fabric":             "Fabric",
    "quilt":              "Quilt",
  };

  // ── Loader version picker (no-JAR / no-script packs) ────────────────────
  function initLoaderPicker(detectedLoader) {
    var pickerPanel = document.getElementById("loader-picker-panel");
    var typeWrap    = document.getElementById("loader-type-wrap");
    var typeSel     = document.getElementById("loader-type-select");
    var nameEl      = document.getElementById("loader-display-name");
    var verSel      = document.getElementById("loader-version-select");
    if (!pickerPanel) return;

    // Always show the picker — never fall back to static links
    pickerPanel.classList.remove("d-none");

    if (detectedLoader && detectedLoader.type) {
      // Auto-detected: hide type selector, set name, fetch versions immediately
      if (typeWrap) typeWrap.classList.add("d-none");
      if (nameEl) nameEl.textContent = detectedLoader.display_name || detectedLoader.type;
      fetchLoaderVersions(detectedLoader.type);
    } else {
      // Unknown loader: show type selector, let user drive
      if (typeWrap) typeWrap.classList.remove("d-none");
      if (nameEl) nameEl.textContent = "Mod Loader";
      if (verSel) verSel.innerHTML = '<option value="">Select a loader above</option>';
      if (typeSel) {
        typeSel.value = "";
        typeSel.onchange = function () {
          var type = typeSel.value;
          if (!type) {
            if (verSel) verSel.innerHTML = '<option value="">Select a loader above</option>';
            if (nameEl) nameEl.textContent = "Mod Loader";
            _detectedLoader = null;
            return;
          }
          var displayName = _LOADER_DISPLAY_NAMES[type] || type;
          if (nameEl) nameEl.textContent = displayName;
          _detectedLoader = { type: type, display_name: displayName };
          fetchLoaderVersions(type);
        };
      }
    }
  }

  function fetchLoaderVersions(loaderType) {
    var sel    = document.getElementById("loader-version-select");
    var status = document.getElementById("loader-install-status");
    if (sel) sel.innerHTML = '<option value="">Loading versions…</option>';

    fetch("/api/v2/crafty/JarCache")
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (res.status !== "ok" || !res.data) throw new Error("JarCache unavailable");

        var versions = [];
        Object.values(res.data).forEach(function (cat) {
          var typeData = (cat.types || {})[loaderType];
          if (typeData && typeData.versions) {
            versions = Object.keys(typeData.versions);
          }
        });

        if (!versions.length) throw new Error("No versions found for " + loaderType);

        versions.sort().reverse();

        if (sel) {
          sel.innerHTML = "";
          versions.forEach(function (v) {
            var opt = document.createElement("option");
            opt.value = v;
            opt.textContent = v;
            if (_minecraftVersion && v.startsWith(_minecraftVersion + "-")) {
              opt.selected = true;
            }
            sel.appendChild(opt);
          });
        }
        if (status) status.textContent = "";
      })
      .catch(function (err) {
        if (sel) sel.innerHTML = '<option value="">Failed to load versions</option>';
        if (status) status.textContent = "Could not load versions: " + err.message;
      });
  }

  // ── Two-step Phase 2 for loader install ──────────────────────────────────
  function createServerForLoader(installerFilename, loaderVersion) {
    var statusEl = document.getElementById("loader-install-status");
    markActive("step-finalize");

    var form          = document.getElementById("modpack-form");
    var javaVersionEl = document.getElementById("jar-java-version");
    var javaSelection = javaVersionEl ? javaVersionEl.value : "java";
    var serverPort    = parseInt(form.querySelector("[name=port]").value, 10);

    var payload = {
      name: form.querySelector("[name=name]").value.trim(),
      monitoring_type: "minecraft_java",
      create_type: "minecraft_java",
      minecraft_java_monitoring_data: { host: "127.0.0.1", port: serverPort },
      minecraft_java_create_data: {
        create_type: "import_server",
        import_server_create_data: {
          archive_name:           _archiveName,
          archive_internal_path:  "",
          jarfile:                installerFilename,
          mem_min:                parseFloat(form.querySelector("[name=mem_min]").value),
          mem_max:                parseFloat(form.querySelector("[name=mem_max]").value),
          server_properties_port: serverPort,
          agree_to_eula:          true,
          java_selection:         javaSelection,
        },
      },
    };

    var roleSelects = form.querySelectorAll("[name=roles]");
    var roles = [];
    roleSelects.forEach(function (sel) {
      Array.from(sel.selectedOptions || []).forEach(function (opt) {
        roles.push(parseInt(opt.value, 10));
      });
    });
    if (roles.length) payload.roles = roles;

    // Phase 2a: create and extract the server
    fetch("/api/v2/servers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (res.status !== "ok") {
          throw new Error(res.error_data || res.error || "Server creation failed");
        }
        var serverId = res.data && res.data.new_server_uuid;
        if (!serverId) throw new Error("No server ID returned");

        var loaderDisplayName = (_detectedLoader && _detectedLoader.display_name)
          ? _detectedLoader.display_name : "loader";
        if (statusEl) statusEl.textContent = "Downloading " + loaderDisplayName + " installer…";
        markDone("step-extract");

        // Phase 2b: download the loader installer into the server directory
        return fetch("/api/v2/crafty/modpack/install-loader", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            server_id:      serverId,
            loader_type:    _detectedLoader.type,
            loader_version: loaderVersion,
            java_selection: javaSelection,
          }),
        })
          .then(function (r) { return r.json(); })
          .then(function (res2) {
            if (res2.status !== "ok") {
              throw new Error(res2.error_data || res2.error || "Loader install failed");
            }
            markDone("step-finalize");
            window.location.href = "/panel/server_detail?id=" + serverId;
          });
      })
      .catch(function (err) {
        markError("step-finalize");
        showError(err.message);
        submitDisable(false);
        var loaderBtn = document.getElementById("loader-install-btn");
        if (loaderBtn) loaderBtn.disabled = false;
        if (statusEl) statusEl.textContent = "";
      });
  }

  // ── JAR config panel ─────────────────────────────────────────────────────
  function showJarConfigPanel(jarCandidates, scriptCandidates, isInstaller, detectedLoader) {
    var panel         = document.getElementById("jar-config-panel");
    var list          = document.getElementById("jar-candidates-list");
    var overrideWrap  = document.getElementById("jar-override-wrap");
    var installerNote = document.getElementById("installer-note");
    var noJarsPanel   = document.getElementById("no-jars-panel");
    var javaWrap      = document.getElementById("jar-java-version-wrap");
    if (!panel) return;

    // Clear stale radio buttons from a previous run
    if (list) list.innerHTML = "";

    // Use scripts as fallback when no JARs are present
    var usingScripts = (!jarCandidates || jarCandidates.length === 0)
                       && scriptCandidates && scriptCandidates.length > 0;
    var candidates = usingScripts ? scriptCandidates : (jarCandidates || []);

    if (candidates.length > 0) {
      candidates.forEach(function (name, i) {
        var div = document.createElement("div");
        div.className = "form-check";
        var uid   = "jar-radio-" + i;
        var label = name;
        if (i === 0) label += ' <span class="badge badge-info ml-1">recommended</span>';
        if (name.endsWith("-installer.jar")) {
          label += ' <span class="badge badge-warning ml-1">installer</span>';
        }
        if (name.endsWith(".sh") || name.endsWith(".bat")) {
          label += ' <span class="badge badge-secondary ml-1">launch script</span>';
        }
        div.innerHTML =
          '<input class="form-check-input" type="radio" name="jar_select"'
          + ' id="' + uid + '" value="' + name + '"'
          + (i === 0 ? " checked" : "")
          + ">"
          + '<label class="form-check-label" for="' + uid + '">'
          + "<code>" + label + "</code>"
          + "</label>";
        if (list) list.appendChild(div);
      });
      if (overrideWrap)  overrideWrap.classList.add("d-none");
      if (noJarsPanel)   noJarsPanel.classList.add("d-none");
      if (installerNote) installerNote.classList.toggle("d-none", !isInstaller);
      if (javaWrap) javaWrap.classList.remove("d-none");
    } else {
      // Neither JARs nor scripts found — show loader picker
      if (overrideWrap) overrideWrap.classList.remove("d-none");
      if (noJarsPanel)  noJarsPanel.classList.remove("d-none");
      if (installerNote) installerNote.classList.add("d-none");
      if (javaWrap) javaWrap.classList.remove("d-none");
      initLoaderPicker(detectedLoader || null);
    }

    panel.classList.remove("d-none");
  }

  // ── Called when download completes (from WS event or polling) ────────────
  function onDownloadComplete(data) {
    markDone("step-download");
    _archiveName    = data.archive_name   || _archiveName;
    _detectedJar    = data.detected_jar   || "";
    _launchScript   = data.launch_script  || "";
    _detectedLoader = data.detected_loader || null;

    var jarCandidates    = data.jar_candidates    || [];
    var scriptCandidates = data.script_candidates || [];
    var isInstaller      = !!data.is_installer;

    markActive("step-extract");
    showJarConfigPanel(jarCandidates, scriptCandidates, isInstaller, _detectedLoader);
  }

  // ── Phase 2: create the server (JAR / script path) ───────────────────────
  function createServer(jarOverride) {
    setStep("step-finalize", "active");

    var form    = document.getElementById("modpack-form");
    var jarfile = jarOverride || _detectedJar;

    // Java version from the dropdown inside the config panel
    var javaVersionEl = document.getElementById("jar-java-version");
    var javaSelection = javaVersionEl ? javaVersionEl.value : "java";

    var serverPort = parseInt(form.querySelector("[name=port]").value, 10);
    var payload = {
      name: form.querySelector("[name=name]").value.trim(),
      monitoring_type: "minecraft_java",
      create_type: "minecraft_java",
      minecraft_java_monitoring_data: {
        host: "127.0.0.1",
        port: serverPort,
      },
      minecraft_java_create_data: {
        create_type: "import_server",
        import_server_create_data: {
          archive_name:           _archiveName,
          archive_internal_path:  "",
          jarfile:                jarfile,
          mem_min:                parseFloat(form.querySelector("[name=mem_min]").value),
          mem_max:                parseFloat(form.querySelector("[name=mem_max]").value),
          server_properties_port: serverPort,
          agree_to_eula:          true,
          java_selection:         javaSelection,
        },
      },
    };

    // Collect selected roles
    var roleSelects = form.querySelectorAll("[name=roles]");
    var roles = [];
    roleSelects.forEach(function (sel) {
      Array.from(sel.selectedOptions || []).forEach(function (opt) {
        roles.push(parseInt(opt.value, 10));
      });
    });
    if (roles.length) payload.roles = roles;

    fetch("/api/v2/servers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (res.status === "ok") {
          markDone("step-finalize");
          var serverId = res.data && res.data.new_server_uuid;
          if (serverId) {
            window.location.href = "/panel/server_detail?id=" + serverId;
          } else {
            window.location.href = "/panel/dashboard";
          }
        } else {
          markError("step-finalize");
          showError(
            "Server creation failed: " + (res.error_data || res.error || "Unknown error")
          );
          submitDisable(false);
        }
      })
      .catch(function (err) {
        markError("step-finalize");
        showError("Server creation failed: " + err.message);
        submitDisable(false);
      });
  }

  // ── Reset UI to initial state ────────────────────────────────────────────
  function resetUI() {
    hideError();
    pendingAll();
    setProgress(0);
    var wrap = document.getElementById("dl-progress-wrap");
    if (wrap) wrap.classList.add("d-none");

    var panel = document.getElementById("jar-config-panel");
    if (panel) panel.classList.add("d-none");
    var list = document.getElementById("jar-candidates-list");
    if (list) list.innerHTML = "";
    var jarIn = document.getElementById("jar-override");
    if (jarIn) jarIn.value = "";
    var javaWrap = document.getElementById("jar-java-version-wrap");
    if (javaWrap) javaWrap.classList.remove("d-none");

    // Reset loader picker
    _detectedLoader = null;
    var loaderTypeWrap = document.getElementById("loader-type-wrap");
    if (loaderTypeWrap) loaderTypeWrap.classList.add("d-none");
    var loaderTypeSel = document.getElementById("loader-type-select");
    if (loaderTypeSel) { loaderTypeSel.value = ""; loaderTypeSel.onchange = null; }
    var loaderNameEl = document.getElementById("loader-display-name");
    if (loaderNameEl) loaderNameEl.textContent = "Mod Loader";
    var loaderVerSel = document.getElementById("loader-version-select");
    if (loaderVerSel) loaderVerSel.innerHTML = '<option value="">Select a loader above</option>';
    var loaderStatus = document.getElementById("loader-install-status");
    if (loaderStatus) loaderStatus.textContent = "";
    var loaderBtn = document.getElementById("loader-install-btn");
    if (loaderBtn) loaderBtn.disabled = false;
    var loaderSkipBtn = document.getElementById("loader-skip-btn");
    if (loaderSkipBtn) loaderSkipBtn.disabled = false;

    _downloadFinished = false;
    stopPolling();
  }

  // ── DOMContentLoaded ─────────────────────────────────────────────────────
  document.addEventListener("DOMContentLoaded", function () {
    var form = document.getElementById("modpack-form");
    if (!form) return;

    // Toggle API key input visibility when "Use saved key" checkbox changes
    var useSavedKey = document.getElementById("use-saved-key");
    if (useSavedKey) {
      useSavedKey.addEventListener("change", function () {
        var wrap  = document.getElementById("api-key-input-wrap");
        var input = document.getElementById("cf-api-key");
        if (!wrap) return;
        var hidden = this.checked;
        wrap.classList.toggle("d-none", hidden);
        if (input) input.required = !hidden;
      });
    }

    // Single "Create Server" button — handles JAR, script, loader, and skip flows
    var jarConfirmBtn = document.getElementById("jar-confirm-btn");
    if (jarConfirmBtn) {
      jarConfirmBtn.addEventListener("click", function () {
        var noJarsPanel = document.getElementById("no-jars-panel");
        var inLoaderMode = noJarsPanel && !noJarsPanel.classList.contains("d-none");

        if (inLoaderMode) {
          // Loader mode: install if a version is chosen, otherwise skip
          var verSel = document.getElementById("loader-version-select");
          var loaderVersion = verSel ? verSel.value : "";
          var panel = document.getElementById("jar-config-panel");
          if (panel) panel.classList.add("d-none");
          markDone("step-extract");

          if (loaderVersion && _detectedLoader && _detectedLoader.type) {
            var statusEl = document.getElementById("loader-install-status");
            if (statusEl) statusEl.textContent = "Creating server…";
            var installerFilename = _detectedLoader.type + "-" + loaderVersion + ".jar";
            createServerForLoader(installerFilename, loaderVersion);
          } else {
            createServer("");
          }
          return;
        }

        // JAR / script mode: read selected radio or text fallback
        var selected = "";
        var radios = document.querySelectorAll('[name="jar_select"]');
        for (var i = 0; i < radios.length; i++) {
          if (radios[i].checked) { selected = radios[i].value; break; }
        }
        if (!selected) {
          var jarIn = document.getElementById("jar-override");
          selected = jarIn ? jarIn.value.trim() : "";
        }
        if (!selected) {
          alert("Please select or enter the server JAR filename.");
          return;
        }
        _detectedJar = selected;
        var panel = document.getElementById("jar-config-panel");
        if (panel) panel.classList.add("d-none");
        markDone("step-extract");
        createServer(selected);
      });
    }

    // Phase 1 form submission
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      resetUI();
      showProgressCol();
      submitDisable(true);
      hideError();

      var modpackInput = form.querySelector("[name=modpack_input]").value.trim();
      var apiKeyEl     = form.querySelector("[name=api_key]");
      var apiKey       = apiKeyEl ? apiKeyEl.value.trim() : "";
      var saveKeyEl    = form.querySelector("[name=save_key]");
      var saveKey      = saveKeyEl ? saveKeyEl.checked : false;

      markActive("step-lookup");

      fetch("/api/v2/crafty/modpack/fetch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          modpack_input: modpackInput,
          api_key:       apiKey,
          save_key:      saveKey,
        }),
      })
        .then(function (r) { return r.json(); })
        .then(function (res) {
          if (res.status !== "ok") {
            markError("step-lookup");
            showError(res.error_data || res.error || "Failed to look up modpack");
            submitDisable(false);
            return;
          }

          var d = res.data;
          _archiveName       = d.archive_name;
          _modName           = d.mod_name;
          _modVersion        = d.mod_version;
          _minecraftVersion  = d.minecraft_version;
          _cfModId           = d.cf_mod_id;
          _cfFileId          = d.cf_file_id;

          markDone("step-lookup");
          markDone("step-serverpack");
          markActive("step-download");
          setProgress(0);
          document.getElementById("dl-progress-wrap").classList.remove("d-none");

          // Start polling as a WebSocket-disconnect safety net
          startPolling();
        })
        .catch(function (err) {
          markError("step-lookup");
          showError("Request failed: " + err.message);
          submitDisable(false);
        });
    });

    // WebSocket event bindings (global `webSocket` from base.html)
    if (typeof webSocket !== "undefined") {
      webSocket.on("modpack_download_progress", function (data) {
        setProgress(data.percent || 0);
      });

      webSocket.on("modpack_download_complete", function (data) {
        if (_downloadFinished) return;
        _downloadFinished = true;
        stopPolling();
        onDownloadComplete(data);
      });

      webSocket.on("modpack_download_error", function (data) {
        if (_downloadFinished) return;
        _downloadFinished = true;
        stopPolling();
        markError("step-download");
        showError("Download failed: " + (data.error || "Unknown error"));
        submitDisable(false);
      });
    }
  });
})();
