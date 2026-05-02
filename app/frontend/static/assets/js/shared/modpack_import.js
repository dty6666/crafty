/**
 * Modpack import wizard — Phase 1 (fetch) + Phase 2 (create server).
 *
 * WebSocket events consumed:
 *   modpack_download_progress  { percent: 0-100 }
 *   modpack_download_complete  { archive_name, detected_jar, launch_script,
 *                                jar_candidates, script_candidates, is_installer }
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

  // ── JAR config panel ─────────────────────────────────────────────────────
  function showJarConfigPanel(jarCandidates, scriptCandidates, isInstaller) {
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
      // Neither JARs nor scripts found — show manual input and mod loader install links
      if (overrideWrap) overrideWrap.classList.remove("d-none");
      if (noJarsPanel)  noJarsPanel.classList.remove("d-none");
      if (installerNote) installerNote.classList.add("d-none");
      if (javaWrap) javaWrap.classList.remove("d-none");
    }

    panel.classList.remove("d-none");
  }

  // ── Called when download completes (from WS event or polling) ────────────
  function onDownloadComplete(data) {
    markDone("step-download");
    _archiveName  = data.archive_name  || _archiveName;
    _detectedJar  = data.detected_jar  || "";
    _launchScript = data.launch_script || "";

    var jarCandidates    = data.jar_candidates    || [];
    var scriptCandidates = data.script_candidates || [];
    var isInstaller      = !!data.is_installer;

    markActive("step-extract");
    showJarConfigPanel(jarCandidates, scriptCandidates, isInstaller);
  }

  // ── Phase 2: create the server ───────────────────────────────────────────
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

    // JAR confirm button — reads selected radio or text fallback
    var jarConfirmBtn = document.getElementById("jar-confirm-btn");
    if (jarConfirmBtn) {
      jarConfirmBtn.addEventListener("click", function () {
        var selected = "";

        // Try radio buttons first
        var radios = document.querySelectorAll('[name="jar_select"]');
        for (var i = 0; i < radios.length; i++) {
          if (radios[i].checked) {
            selected = radios[i].value;
            break;
          }
        }

        // Fall back to manual text input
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
