(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  const state = {
    sysInfo: null,
    servers: [],
    activeId: null,
    activeTab: "dashboard",
    ws: null,
    logs: [],
    cmdHistory: [],
    cmdHistoryIdx: -1,
    cpuSeries: Array(30).fill(0),
    ramSeries: Array(30).fill(0),
    propsData: null,
    propsCategory: "all",
    propsRawMode: false,
    playersData: null,
    playerSubtab: "ops",
    pluginSubtab: "installed",
    installedPlugins: [],
    pluginUpdates: {},
    modrinthLoadedFor: null,
    modrinthCategory: "all",
    modrinthOffset: 0,
    modrinthLimit: 24,
    modrinthTotal: 0,
    modrinthItems: [],
    modrinthHasMore: false,
    modrinthLoading: false,
    wizardStep: 1,
    wizardCreating: false,
    routerUrl: "",
    minekubeAddress: "",
  };

  // -------------------------------------------------------------------------
  // Helpers
  // -------------------------------------------------------------------------

  async function api(path, opts = {}) {
    const headers = opts.body instanceof FormData ? {} : { "Content-Type": "application/json" };
    const res = await fetch(path, {
      headers: { ...headers, ...(opts.headers || {}) },
      ...opts,
    });
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    if (!res.ok) {
      throw new Error((data && (data.detail || data.message)) || `요청 실패 (${res.status})`);
    }
    return data;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function toast(msg, type = "info") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    $("#toast-container").appendChild(el);
    setTimeout(() => el.remove(), 3800);
  }

  function confirmModal(title, message, okLabel = "확인", danger = true) {
    return new Promise((resolve) => {
      $("#confirm-title").textContent = title;
      $("#confirm-message").textContent = message;
      const okBtn = $("#btn-confirm-ok");
      okBtn.textContent = okLabel;
      okBtn.className = `btn ${danger ? "btn-danger" : "btn-primary"}`;
      $("#confirm-modal").classList.remove("hidden");

      const cleanup = (val) => {
        $("#confirm-modal").classList.add("hidden");
        okBtn.onclick = null;
        $("#btn-confirm-cancel").onclick = null;
        resolve(val);
      };
      okBtn.onclick = () => cleanup(true);
      $("#btn-confirm-cancel").onclick = () => cleanup(false);
    });
  }

  function copyText(text, label = "주소") {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(
        () => toast(`${label}가 복사되었습니다: ${text}`, "success"),
        () => fallbackCopy(text, label)
      );
    } else {
      fallbackCopy(text, label);
    }
  }

  function fallbackCopy(text, label) {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    toast(`${label}가 복사되었습니다: ${text}`, "success");
  }

  async function openExternalUrl(url) {
    try {
      await api("/api/system/open-url", {
        method: "POST",
        body: JSON.stringify({ url }),
      });
    } catch {
      window.open(url, "_blank", "noopener");
    }
  }

  function formatBytes(bytes) {
    if (!bytes) return "0 B";
    const units = ["B", "KB", "MB", "GB"];
    let i = 0;
    let v = bytes;
    while (v >= 1024 && i < units.length - 1) {
      v /= 1024;
      i++;
    }
    return `${v.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
  }

  function formatUptime(sec) {
    const h = String(Math.floor(sec / 3600)).padStart(2, "0");
    const m = String(Math.floor((sec % 3600) / 60)).padStart(2, "0");
    const s = String(sec % 60).padStart(2, "0");
    return `${h}:${m}:${s}`;
  }

  function statusLabel(status) {
    return (
      {
        stopped: "정지됨",
        starting: "시작 중...",
        running: "실행 중",
        stopping: "종료 중...",
        crashed: "비정상 종료",
      }[status] || status
    );
  }

  function ramHintText(mb) {
    const gb = mb / 1024;
    if (gb <= 2) return "소규모(2~4명) 바닐라/가벼운 플러그인 서버에 적합합니다.";
    if (gb <= 4.5) return "일반적인 5~10명 규모 서버에 가장 권장되는 메모리입니다.";
    if (gb <= 8) return "다수의 플러그인과 10~25명 규모 서버에 넉넉합니다.";
    return "대규모 서버용 설정입니다. (너무 큰 힙은 GC 지연을 유발할 수 있습니다)";
  }

  function getActiveServer() {
    return state.servers.find((s) => s.id === state.activeId) || null;
  }

  // -------------------------------------------------------------------------
  // System Info & Server List
  // -------------------------------------------------------------------------

  async function loadSystemInfo() {
    try {
      const info = await api("/api/system/info");
      state.sysInfo = info;
      $("#sys-java").textContent = info.java.installed
        ? `Java ${info.java.major || info.java.version}`
        : "미설치 (필요)";
      $("#sys-java").style.color = info.java.installed && (info.java.major || 0) >= 21 ? "#34d399" : "#f87171";

      const javaAlert = $("#java-alert-banner");
      if (!info.java.installed) {
        $("#java-alert-text").textContent = "이 PC에 Java가 설치되어 있지 않습니다. Java 21(LTS)을 설치한 뒤 앱을 다시 열어주세요.";
        javaAlert.classList.remove("hidden");
      } else if ((info.java.major || 0) > 0 && info.java.major < 21) {
        $("#java-alert-text").textContent = `현재 Java ${info.java.major} 버전입니다. 최신 Paper/Purpur 서버는 Java 21 이상을 권장합니다.`;
        javaAlert.classList.remove("hidden");
      } else {
        javaAlert.classList.add("hidden");
      }
      $("#sys-ram").textContent = `${(info.total_ram_mb / 1024).toFixed(1)} GB`;
      $("#sys-ip").textContent = info.local_ip;

      const maxRam = Math.max(2048, info.max_recommended_ram_mb || 8192);
      $("#wiz-ram").max = String(maxRam);
      $("#cfg-ram").max = String(maxRam);
      const defRam = Math.min(4096, maxRam);
      $("#wiz-ram").value = String(defRam);
      updateRamDisplay("#wiz-ram", "#wiz-ram-display", "#wiz-ram-hint");
    } catch (e) {
      console.error(e);
    }
  }

  async function loadServers(selectId = null) {
    const data = await api("/api/servers");
    state.servers = data.servers || [];
    renderSidebar();

    if (state.servers.length === 0) {
      state.activeId = null;
      disconnectWs();
      $("#empty-state").classList.remove("hidden");
      $("#server-workspace").classList.add("hidden");
      return;
    }

    $("#empty-state").classList.add("hidden");
    $("#server-workspace").classList.remove("hidden");

    const targetId =
      selectId ||
      (state.activeId && state.servers.some((s) => s.id === state.activeId)
        ? state.activeId
        : state.servers[0].id);

    if (targetId !== state.activeId) {
      selectServer(targetId);
    } else {
      renderServerHeader(getActiveServer());
    }
  }

  function renderSidebar() {
    const list = $("#server-list");
    if (!state.servers.length) {
      list.innerHTML = `<div class="empty-inline">생성된 서버가 없습니다.<br/>위 버튼으로 첫 서버를 만들어보세요!</div>`;
      return;
    }
    list.innerHTML = state.servers
      .map(
        (s) => `
      <button class="server-item ${s.id === state.activeId ? "active" : ""}" data-sid="${s.id}">
        <div class="server-item-top">
          <span class="status-dot ${s.status}"></span>
          <span class="server-item-name">${escapeHtml(s.name)}</span>
        </div>
        <div class="server-item-meta">
          <span>${s.software.toUpperCase()} ${escapeHtml(s.mc_version)}</span>
          <span>${s.status === "running" ? `${s.online_count}/${s.max_players}명` : statusLabel(s.status)}</span>
        </div>
      </button>
    `
      )
      .join("");

    $$(".server-item").forEach((btn) => {
      btn.onclick = () => selectServer(btn.dataset.sid);
    });
  }

  function selectServer(serverId) {
    state.activeId = serverId;
    state.logs = [];
    state.installedPlugins = [];
    state.pluginUpdates = {};
    state.cpuSeries = Array(30).fill(0);
    state.ramSeries = Array(30).fill(0);
    state.modrinthLoadedFor = null;
    renderSidebar();

    const srv = getActiveServer();
    if (!srv) return;
    renderServerHeader(srv);
    updateMetricsUI(srv);
    connectWs(serverId);
    loadActiveTabData();
  }

  function renderServerHeader(srv) {
    if (!srv) return;
    $("#hdr-status-dot").className = `status-dot ${srv.status}`;
    $("#hdr-server-name").textContent = srv.name;
    const swBadge = $("#hdr-software-badge");
    swBadge.textContent = srv.software.toUpperCase();
    swBadge.className = `badge ${srv.software === "purpur" ? "badge-purpur" : "badge-paper"}`;
    $("#hdr-version-badge").textContent = `MC ${srv.mc_version}`;

    const port = srv.port || 25565;
    const localIp = (state.sysInfo && state.sysInfo.local_ip) || "127.0.0.1";
    $("#hdr-local-addr").textContent = `localhost:${port}`;
    $("#hdr-lan-addr").textContent = `${localIp}:${port}`;
    const mkAddr = srv.minekube_address || "";
    $("#btn-copy-minekube-hdr").classList.toggle("hidden", !mkAddr);
    if (mkAddr) $("#hdr-minekube-addr").textContent = mkAddr;
    $("#tab-online-pill").textContent = String(srv.online_count || 0);

    const isRunning = srv.status === "running" || srv.status === "starting";
    const isStopping = srv.status === "stopping";
    $("#btn-start").classList.toggle("hidden", isRunning || isStopping);
    $("#btn-restart").classList.toggle("hidden", !isRunning);
    $("#btn-stop").classList.toggle("hidden", !isRunning);
    $("#btn-kill").classList.toggle("hidden", !(isRunning || isStopping));
  }

  // -------------------------------------------------------------------------
  // WebSocket Live Console & Metrics
  // -------------------------------------------------------------------------

  function disconnectWs() {
    if (state.ws) {
      state.ws.onclose = null;
      state.ws.close();
      state.ws = null;
    }
  }

  function connectWs(serverId) {
    disconnectWs();
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${location.host}/ws/servers/${serverId}`);
    state.ws = ws;
    $("#ws-badge").textContent = "연결 중...";

    ws.onopen = () => {
      $("#ws-badge").textContent = "실시간 연결됨";
    };

    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (state.activeId !== serverId) return;

      if (msg.type === "init") {
        patchServerLocal(msg.server);
        state.logs = msg.logs || [];
        renderConsoleAll();
        updateMetricsUI(msg.server);
      } else if (msg.type === "log") {
        state.logs.push(msg.entry);
        if (state.logs.length > 1500) state.logs.shift();
        appendConsoleLine(msg.entry);
      } else if (msg.type === "status") {
        patchServerLocal(msg.server);
        updateMetricsUI(msg.server);
        if (state.activeTab === "players") loadPlayers();
      } else if (msg.type === "metrics") {
        const srv = getActiveServer();
        if (srv) {
          srv.status = msg.status;
          srv.cpu_percent = msg.cpu_percent;
          srv.ram_used_mb = msg.ram_used_mb;
          srv.uptime = msg.uptime;
          srv.online_count = msg.online_count;
          updateMetricsUI(srv);
          renderSidebar();
        }
      } else if (msg.type === "players") {
        const srv = getActiveServer();
        if (srv) {
          srv.online_players = msg.online || [];
          srv.online_count = srv.online_players.length;
          updateMetricsUI(srv);
          renderServerHeader(srv);
          if (state.activeTab === "players") loadPlayers();
        }
      } else if (msg.type === "minekube") {
        const srv = getActiveServer();
        if (srv && msg.address) {
          srv.minekube_address = msg.address;
          state.minekubeAddress = msg.address;
          renderServerHeader(srv);
          if (state.activeTab === "network") loadNetworkTab();
          toast(`Minekube 외부 주소가 연결되었습니다: ${msg.address}`, "success");
        }
      } else if (msg.type === "error") {
        toast(msg.message, "error");
      }
    };

    ws.onclose = () => {
      if (state.activeId === serverId) {
        $("#ws-badge").textContent = "재연결 대기...";
        setTimeout(() => {
          if (state.activeId === serverId) connectWs(serverId);
        }, 2500);
      }
    };
  }

  function patchServerLocal(updated) {
    const idx = state.servers.findIndex((s) => s.id === updated.id);
    if (idx >= 0) state.servers[idx] = { ...state.servers[idx], ...updated };
    renderSidebar();
    if (state.activeId === updated.id) renderServerHeader(state.servers[idx] || updated);
  }

  function updateMetricsUI(srv) {
    if (!srv) return;
    $("#m-status").textContent = statusLabel(srv.status);
    $("#m-uptime").textContent = `가동 시간 ${formatUptime(srv.uptime || 0)}`;
    $("#m-players").textContent = `${srv.online_count || 0} / ${srv.max_players || 20}`;
    $("#m-players-sub").textContent =
      srv.online_count > 0
        ? (srv.online_players || []).map((p) => p.name).slice(0, 4).join(", ")
        : "현재 접속자 없음";
    $("#tab-online-pill").textContent = String(srv.online_count || 0);

    const cpu = Number(srv.cpu_percent || 0);
    const ram = Number(srv.ram_used_mb || 0);
    const maxRam = Number(srv.ram_mb || 4096);
    const ramPct = Math.min(100, Math.round((ram / Math.max(1, maxRam)) * 100));

    $("#m-cpu").textContent = `${cpu.toFixed(1)}%`;
    $("#bar-cpu").style.width = `${Math.min(100, cpu)}%`;
    $("#m-ram").textContent = ram >= 1024 ? `${(ram / 1024).toFixed(2)} GB` : `${Math.round(ram)} MB`;
    $("#bar-ram").style.width = `${ramPct}%`;
    $("#m-ram-max").textContent = `할당량 ${maxRam.toLocaleString()} MB (${ramPct}%)`;

    state.cpuSeries.push(cpu);
    state.cpuSeries.shift();
    state.ramSeries.push(ramPct);
    state.ramSeries.shift();
    drawSparkline($("#chart-cpu"), state.cpuSeries, "#10b981");
    drawSparkline($("#chart-ram"), state.ramSeries, "#38bdf8");
  }

  function drawSparkline(canvas, data, color) {
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    const step = w / (data.length - 1);
    ctx.beginPath();
    data.forEach((v, i) => {
      const x = i * step;
      const y = h - 3 - (Math.min(100, Math.max(0, v)) / 100) * (h - 6);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.lineTo(w, h);
    ctx.lineTo(0, h);
    ctx.closePath();
    ctx.fillStyle = color + "24";
    ctx.fill();
  }

  function renderConsoleAll() {
    const out = $("#console-output");
    const filter = ($("#console-filter").value || "").trim().toLowerCase();
    const frag = document.createDocumentFragment();
    for (const entry of state.logs) {
      if (filter && !entry.text.toLowerCase().includes(filter)) continue;
      frag.appendChild(createLogElement(entry));
    }
    out.innerHTML = "";
    out.appendChild(frag);
    if ($("#chk-autoscroll").checked) out.scrollTop = out.scrollHeight;
  }

  function createLogElement(entry) {
    const div = document.createElement("div");
    div.className = `log-line ${entry.level || "info"}`;
    div.innerHTML = `<span class="log-ts">${escapeHtml(entry.ts)}</span><span class="log-text">${escapeHtml(entry.text)}</span>`;
    return div;
  }

  function appendConsoleLine(entry) {
    const filter = ($("#console-filter").value || "").trim().toLowerCase();
    if (filter && !entry.text.toLowerCase().includes(filter)) return;
    const out = $("#console-output");
    out.appendChild(createLogElement(entry));
    while (out.childNodes.length > 800) out.removeChild(out.firstChild);
    if ($("#chk-autoscroll").checked) out.scrollTop = out.scrollHeight;
  }

  async function sendConsoleCommand(cmd) {
    const clean = cmd.trim();
    if (!clean || !state.activeId) return;
    state.cmdHistory.push(clean);
    state.cmdHistoryIdx = state.cmdHistory.length;
    try {
      await api(`/api/servers/${state.activeId}/command`, {
        method: "POST",
        body: JSON.stringify({ command: clean }),
      });
    } catch (e) {
      toast(e.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // Tabs & Active Tab Data Loader
  // -------------------------------------------------------------------------

  function switchTab(tab) {
    state.activeTab = tab;
    $$(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    $$(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
    loadActiveTabData();
  }

  function loadActiveTabData() {
    if (!state.activeId) return;
    if (state.activeTab === "settings") loadSettingsTab();
    else if (state.activeTab === "players") loadPlayers();
    else if (state.activeTab === "plugins") loadPluginsTab();
    else if (state.activeTab === "backups") loadBackups();
    else if (state.activeTab === "network") {
      loadNetworkTab();
    }
  }

  // -------------------------------------------------------------------------
  // Settings & server.properties GUI
  // -------------------------------------------------------------------------

  function updateRamDisplay(sliderSel, dispSel, hintSel) {
    const val = Number($(sliderSel).value);
    $(dispSel).textContent = `${val.toLocaleString()} MB (${(val / 1024).toFixed(1)} GB)`;
    if (hintSel) $(hintSel).textContent = ramHintText(val);
  }

  async function loadSettingsTab() {
    const srv = getActiveServer();
    if (!srv) return;
    $("#cfg-name").value = srv.name || "";
    $("#cfg-ram").value = String(srv.ram_mb || 4096);
    updateRamDisplay("#cfg-ram", "#cfg-ram-display", "#cfg-ram-hint");
    $("#cfg-aikar").checked = srv.use_aikar_flags !== false;
    $("#cfg-java").value = srv.java_path || "";
    $("#cfg-autobackup").value = String(srv.auto_backup_minutes || 0);
    $("#ver-switch-software").value = srv.software || "paper";
    $("#ver-switch-progress-wrap").classList.add("hidden");
    loadVersionSwitcherOptions(srv.mc_version);

    try {
      state.propsData = await api(`/api/servers/${state.activeId}/properties`);
      renderPropertiesCategories();
      renderPropertiesFields();
      $("#props-raw-textarea").value = state.propsData.raw || "";
    } catch (e) {
      toast(e.message, "error");
    }
  }

  async function loadVersionSwitcherOptions(currentVer = null) {
    const soft = $("#ver-switch-software").value || "paper";
    const exp = $("#ver-switch-exp").checked;
    const sel = $("#ver-switch-version");
    sel.innerHTML = `<option value="">${soft.toUpperCase()} 버전 목록 불러오는 중...</option>`;
    try {
      const data = await api(`/api/downloads/${soft}/versions?include_experimental=${exp}`);
      const vers = data.versions || [];
      if (!vers.length) {
        sel.innerHTML = `<option value="">사용 가능한 버전이 없습니다</option>`;
        return;
      }
      const srv = getActiveServer();
      const targetVer = currentVer || (srv && srv.mc_version) || "";
      sel.innerHTML = vers
        .map((v, i) => {
          const isCur = srv && srv.software === soft && v.version === srv.mc_version;
          const selected = v.version === targetVer ? "selected" : "";
          return `<option value="${escapeHtml(v.version)}" ${selected}>${escapeHtml(v.version)}${i === 0 ? " (최신)" : ""}${isCur ? " [현재]" : ""}${v.stable ? "" : " [테스트]"}</option>`;
        })
        .join("");
    } catch (e) {
      sel.innerHTML = `<option value="">불러오기 실패</option>`;
      toast(`버전 목록 조회 실패: ${e.message}`, "error");
    }
  }

  function renderPropertiesCategories() {
    const wrap = $("#props-category-pills");
    const cats = [{ id: "all", label: "전체 보기" }, ...(state.propsData.categories || [])];
    wrap.innerHTML = cats
      .map(
        (c) =>
          `<button class="pill ${state.propsCategory === c.id ? "active" : ""}" data-cat="${c.id}">${escapeHtml(c.label)}</button>`
      )
      .join("");
    wrap.querySelectorAll(".pill").forEach((btn) => {
      btn.onclick = () => {
        state.propsCategory = btn.dataset.cat;
        renderPropertiesCategories();
        renderPropertiesFields();
      };
    });
  }

  function renderPropertiesFields() {
    if (!state.propsData) return;
    const q = ($("#props-search").value || "").trim().toLowerCase();
    const fields = state.propsData.fields.filter((f) => {
      if (state.propsCategory !== "all" && f.category !== state.propsCategory) return false;
      if (q) {
        const hay = `${f.label} ${f.key} ${f.description}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const container = $("#props-fields-list");
    if (!fields.length) {
      container.innerHTML = `<div class="empty-inline span-2">검색 결과가 없습니다.</div>`;
      return;
    }

    container.innerHTML = fields
      .map((f) => {
        let control = "";
        if (f.type === "boolean") {
          const checked = String(f.value).toLowerCase() === "true" ? "checked" : "";
          control = `<input type="checkbox" class="toggle-switch prop-input" data-key="${f.key}" data-type="boolean" ${checked} />`;
        } else if (f.type === "select") {
          const opts = (f.options || [])
            .map(
              (o) =>
                `<option value="${escapeHtml(o.value)}" ${String(f.value) === o.value ? "selected" : ""}>${escapeHtml(o.label)}</option>`
            )
            .join("");
          control = `<select class="input prop-input" data-key="${f.key}" data-type="select">${opts}</select>`;
        } else if (f.type === "number") {
          control = `<input type="number" class="input prop-input" data-key="${f.key}" data-type="number" value="${escapeHtml(f.value)}" min="${f.min ?? ""}" max="${f.max ?? ""}" />`;
        } else {
          control = `<input type="text" class="input prop-input" data-key="${f.key}" data-type="text" value="${escapeHtml(f.value)}" />`;
        }

        if (f.type === "boolean") {
          return `
            <div class="prop-item">
              <div class="prop-item-top">
                <div>
                  <div class="prop-label">${escapeHtml(f.label)}</div>
                  <div class="prop-key mono">${escapeHtml(f.key)}</div>
                </div>
                ${control}
              </div>
              <div class="prop-desc">${escapeHtml(f.description)}</div>
            </div>`;
        }
        return `
          <div class="prop-item">
            <div>
              <div class="prop-label">${escapeHtml(f.label)}</div>
              <div class="prop-key mono">${escapeHtml(f.key)}</div>
            </div>
            ${control}
            <div class="prop-desc">${escapeHtml(f.description)}</div>
          </div>`;
      })
      .join("");

    // Keep local state synced when user edits before switching category
    container.querySelectorAll(".prop-input").forEach((el) => {
      el.onchange = () => {
        const key = el.dataset.key;
        const val = el.dataset.type === "boolean" ? (el.checked ? "true" : "false") : el.value;
        const f = state.propsData.fields.find((x) => x.key === key);
        if (f) f.value = val;
      };
    });
  }

  // -------------------------------------------------------------------------
  // Players Management
  // -------------------------------------------------------------------------

  async function loadPlayers() {
    try {
      state.playersData = await api(`/api/servers/${state.activeId}/players`);
      renderPlayers();
    } catch (e) {
      toast(e.message, "error");
    }
  }

  function renderPlayers() {
    const data = state.playersData;
    if (!data) return;

    $("#chk-whitelist-enabled").checked = !!data.whitelist_enabled;

    // Online players
    const onlineEl = $("#online-players-list");
    if (!data.online.length) {
      onlineEl.innerHTML = `<div class="empty-inline">현재 접속 중인 플레이어가 없습니다.</div>`;
    } else {
      onlineEl.innerHTML = data.online
        .map(
          (p) => `
        <div class="player-card">
          <div class="player-card-top">
            <img class="player-avatar" src="https://mc-heads.net/avatar/${encodeURIComponent(p.name)}/40" alt="" onerror="this.style.visibility='hidden'" />
            <div>
              <div class="player-name">${escapeHtml(p.name)} ${p.is_op ? '<span class="badge badge-amber">OP</span>' : ""}</div>
              <div class="player-sub">접속 시각 ${escapeHtml(p.joined_at || "-")}</div>
            </div>
          </div>
          <div class="player-actions">
            <button class="btn btn-secondary btn-sm" data-pa="${p.is_op ? "deop" : "op"}" data-user="${escapeHtml(p.name)}">${p.is_op ? "OP 해제" : "OP 부여"}</button>
            <button class="btn btn-secondary btn-sm" data-pa="gamemode" data-gm="creative" data-user="${escapeHtml(p.name)}">크리에이티브</button>
            <button class="btn btn-secondary btn-sm" data-pa="gamemode" data-gm="survival" data-user="${escapeHtml(p.name)}">서바이벌</button>
            <button class="btn btn-ghost-danger btn-sm" data-pa="kick" data-user="${escapeHtml(p.name)}">킥</button>
            <button class="btn btn-danger btn-sm" data-pa="ban" data-user="${escapeHtml(p.name)}">밴</button>
          </div>
        </div>`
        )
        .join("");

      onlineEl.querySelectorAll("[data-pa]").forEach((btn) => {
        btn.onclick = () =>
          runPlayerAction(btn.dataset.user, btn.dataset.pa, "", btn.dataset.gm || null);
      });
    }

    // Subtab form UI
    const sub = state.playerSubtab;
    $$("#player-subtabs .pill").forEach((p) => p.classList.toggle("active", p.dataset.subtab === sub));
    $("#player-add-reason").classList.toggle("hidden", sub !== "banned");
    $("#btn-player-add").textContent =
      sub === "ops" ? "관리자 추가" : sub === "whitelist" ? "화이트리스트 추가" : "플레이어 차단";

    const listEl = $("#player-list-body");
    const items = sub === "ops" ? data.ops : sub === "whitelist" ? data.whitelist : data.banned;
    if (!items.length) {
      listEl.innerHTML = `<div class="empty-inline">등록된 플레이어가 없습니다.</div>`;
      return;
    }

    const removeAction = sub === "ops" ? "deop" : sub === "whitelist" ? "whitelist_remove" : "pardon";
    const removeLabel = sub === "ops" ? "OP 해제" : sub === "whitelist" ? "제거" : "차단 해제";

    listEl.innerHTML = items
      .map(
        (item) => `
      <div class="list-row">
        <div class="list-row-left">
          <img class="player-avatar" src="https://mc-heads.net/avatar/${encodeURIComponent(item.name || "Steve")}/36" alt="" onerror="this.style.visibility='hidden'" />
          <div>
            <div class="list-row-title">${escapeHtml(item.name)}</div>
            <div class="list-row-sub mono">${escapeHtml(sub === "banned" ? `사유: ${item.reason || "없음"}` : item.uuid || "")}</div>
          </div>
        </div>
        <div class="list-row-actions">
          <button class="btn btn-ghost-danger btn-sm" data-rm-user="${escapeHtml(item.name)}">${removeLabel}</button>
        </div>
      </div>`
      )
      .join("");

    listEl.querySelectorAll("[data-rm-user]").forEach((btn) => {
      btn.onclick = () => runPlayerAction(btn.dataset.rmUser, removeAction);
    });
  }

  async function runPlayerAction(username, action, reason = "", gamemode = null) {
    try {
      const res = await api(`/api/servers/${state.activeId}/players/action`, {
        method: "POST",
        body: JSON.stringify({ username, action, reason, gamemode }),
      });
      toast(res.message || "적용되었습니다.", "success");
      state.playersData = res.players;
      renderPlayers();
    } catch (e) {
      toast(e.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // Plugins & Modrinth
  // -------------------------------------------------------------------------

  async function loadPluginsTab() {
    await loadInstalledPlugins();
    if (state.pluginSubtab === "modrinth" && state.modrinthLoadedFor !== state.activeId) {
      await searchModrinth();
    }
  }

  async function loadInstalledPlugins() {
    try {
      const data = await api(`/api/servers/${state.activeId}/plugins`);
      state.installedPlugins = data.plugins || [];
      renderInstalledPlugins(state.installedPlugins);
    } catch (e) {
      toast(e.message, "error");
    }
  }

  async function checkAllPluginUpdates(force = true) {
    const btn = $("#btn-check-plugin-updates");
    const sum = $("#plugin-update-summary");
    btn.disabled = true;
    btn.textContent = "확인 중...";
    sum.textContent = "Modrinth에서 설치된 플러그인의 최신 버전을 확인하는 중입니다...";
    try {
      const res = await api(`/api/servers/${state.activeId}/plugins/check-updates?force=${force}`);
      state.pluginUpdates = res.items || {};
      const cnt = Number(res.updates_available || 0);
      const total = Number(res.checked_count || 0);
      if (total === 0) {
        sum.textContent = "설치된 플러그인이 없습니다.";
      } else if (cnt > 0) {
        sum.textContent = `총 ${total}개 확인 완료 · 업데이트 가능한 플러그인 ${cnt}개 발견!`;
        toast(`업데이트 가능한 플러그인 ${cnt}개를 찾았습니다!`, "info");
      } else {
        sum.textContent = `총 ${total}개 확인 완료 · 모든 Modrinth 플러그인이 최신 버전입니다.`;
        toast("모든 플러그인이 최신 버전입니다!", "success");
      }
      $("#btn-update-all-plugins").classList.toggle("hidden", cnt === 0);
      renderInstalledPlugins(state.installedPlugins);
    } catch (e) {
      sum.textContent = `업데이트 확인 실패: ${e.message}`;
      toast(e.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "🔄 전체 업데이트 확인";
    }
  }

  async function updateSinglePlugin(filename, info, triggerBtn = null) {
    if (triggerBtn) {
      triggerBtn.disabled = true;
      triggerBtn.textContent = "업데이트 중...";
    }
    try {
      const res = await api(`/api/servers/${state.activeId}/plugins/update`, {
        method: "POST",
        body: JSON.stringify({
          filename,
          project_id: info.project_id,
          version_id: info.latest_version_id || "",
        }),
      });
      delete state.pluginUpdates[filename];
      state.installedPlugins = res.plugins || [];
      toast(`${filename} → ${res.installed.version_number || res.installed.filename} 업데이트 완료! (재시작 시 적용)`, "success");
      renderInstalledPlugins(state.installedPlugins);
      const remaining = Object.values(state.pluginUpdates).filter((x) => x && x.update_available).length;
      $("#btn-update-all-plugins").classList.toggle("hidden", remaining === 0);
      if (remaining === 0) {
        $("#plugin-update-summary").textContent = "모든 업데이트를 적용했습니다! 서버를 재시작하면 반영됩니다.";
      }
    } catch (e) {
      toast(e.message, "error");
      if (triggerBtn) {
        triggerBtn.disabled = false;
        triggerBtn.textContent = "업데이트";
      }
    }
  }

  function renderInstalledPlugins(plugins) {
    state.installedPlugins = plugins;
    $("#installed-plugin-count").textContent = String(plugins.length);
    const el = $("#installed-plugins-list");
    if (!plugins.length) {
      el.innerHTML = `<div class="empty-inline">설치된 플러그인이 없습니다. 위 영역에 .jar 파일을 놓거나 Modrinth 스토어에서 설치해 보세요!</div>`;
      return;
    }

    el.innerHTML = plugins
      .map((p) => {
        const up = state.pluginUpdates[p.filename];
        let upBadge = "";
        let upBtn = "";
        if (up && up.update_available) {
          upBadge = `<span class="badge badge-amber">업데이트 → ${escapeHtml(up.latest_version)}</span>`;
          upBtn = `<button class="btn btn-primary btn-sm plugin-upd" data-fn="${escapeHtml(p.filename)}">업데이트</button>`;
        } else if (up && up.source === "modrinth") {
          upBadge = `<span class="badge badge-emerald">최신</span>`;
        }
        return `
      <div class="list-row">
        <div class="list-row-left">
          <div>
            <div class="list-row-title">
              ${escapeHtml(p.display_name)}
              ${p.version ? `<span class="badge badge-neutral">${escapeHtml(p.version)}</span>` : ""}
              ${p.enabled ? '<span class="badge badge-emerald">활성</span>' : '<span class="badge badge-amber">비활성</span>'}
              ${upBadge}
            </div>
            <div class="list-row-sub">
              <span class="mono">${escapeHtml(p.filename)}</span> · ${formatBytes(p.size)}
              ${p.description ? ` · ${escapeHtml(p.description)}` : ""}
            </div>
          </div>
        </div>
        <div class="list-row-actions">
          ${upBtn}
          <input type="checkbox" class="toggle-switch plugin-toggle" data-fn="${escapeHtml(p.filename)}" ${p.enabled ? "checked" : ""} title="플러그인 켜기/끄기" />
          <button class="btn btn-ghost-danger btn-sm plugin-del" data-fn="${escapeHtml(p.filename)}">삭제</button>
        </div>
      </div>`;
      })
      .join("");

    el.querySelectorAll(".plugin-upd").forEach((btn) => {
      btn.onclick = () => {
        const fn = btn.dataset.fn;
        const info = state.pluginUpdates[fn];
        if (info) updateSinglePlugin(fn, info, btn);
      };
    });

    el.querySelectorAll(".plugin-toggle").forEach((chk) => {
      chk.onchange = async () => {
        try {
          const res = await api(`/api/servers/${state.activeId}/plugins/${encodeURIComponent(chk.dataset.fn)}/toggle`, {
            method: "POST",
          });
          toast(`${res.enabled ? "활성화" : "비활성화"}했습니다. (재시작 시 적용)`, "success");
          renderInstalledPlugins(res.plugins);
        } catch (e) {
          toast(e.message, "error");
          loadInstalledPlugins();
        }
      };
    });

    el.querySelectorAll(".plugin-del").forEach((btn) => {
      btn.onclick = async () => {
        const ok = await confirmModal("플러그인 삭제", `'${btn.dataset.fn}' 파일을 삭제하시겠습니까?`, "삭제", true);
        if (!ok) return;
        try {
          const res = await api(`/api/servers/${state.activeId}/plugins/${encodeURIComponent(btn.dataset.fn)}`, {
            method: "DELETE",
          });
          toast("플러그인을 삭제했습니다.", "success");
          renderInstalledPlugins(res.plugins);
        } catch (e) {
          toast(e.message, "error");
        }
      };
    });
  }

  async function uploadPluginFiles(files) {
    for (const f of files) {
      const fd = new FormData();
      fd.append("file", f);
      try {
        const res = await api(`/api/servers/${state.activeId}/plugins/upload`, {
          method: "POST",
          body: fd,
        });
        toast(`${f.name} 업로드 완료!`, "success");
        renderInstalledPlugins(res.plugins);
      } catch (e) {
        toast(`${f.name}: ${e.message}`, "error");
      }
    }
  }

  async function searchModrinth(append = false) {
    if (state.modrinthLoading) return;
    state.modrinthLoading = true;

    const q = $("#modrinth-query").value.trim();
    const sort = $("#modrinth-sort").value;
    const filterVer = $("#modrinth-ver-filter").checked;
    const grid = $("#modrinth-results");
    const loadMoreWrap = $("#modrinth-loadmore-wrap");
    const loadMoreBtn = $("#btn-modrinth-loadmore");

    if (!append) {
      state.modrinthOffset = 0;
      state.modrinthItems = [];
      grid.innerHTML = `<div class="empty-inline">Modrinth 플러그인 검색 중...</div>`;
      loadMoreWrap.classList.add("hidden");
    } else {
      loadMoreBtn.disabled = true;
      loadMoreBtn.textContent = "불러오는 중...";
    }

    try {
      const qs = new URLSearchParams({
        q,
        sort,
        category: state.modrinthCategory || "all",
        filter_version: String(filterVer),
        limit: String(state.modrinthLimit),
        offset: String(state.modrinthOffset),
      });
      const data = await api(`/api/servers/${state.activeId}/modrinth/search?${qs}`);
      state.modrinthLoadedFor = state.activeId;
      state.modrinthTotal = Number(data.total_hits || 0);
      state.modrinthHasMore = !!data.has_more;

      const newHits = data.hits || [];
      if (append) {
        const seen = new Set(state.modrinthItems.map((x) => x.project_id));
        newHits.forEach((h) => {
          if (!seen.has(h.project_id)) state.modrinthItems.push(h);
        });
      } else {
        state.modrinthItems = newHits;
      }
      state.modrinthOffset = state.modrinthItems.length;

      const notice = $("#modrinth-notice");
      if (!append && data.fallback_all_versions) {
        notice.textContent = "현재 마인크래프트 버전과 정확히 일치하는 플러그인이 없어 전체 Paper/Purpur 호환 플러그인을 표시합니다.";
        notice.classList.remove("hidden");
      } else if (!append) {
        notice.classList.add("hidden");
      }

      const countEl = $("#modrinth-count-text");
      countEl.textContent = state.modrinthTotal
        ? `총 ${state.modrinthTotal.toLocaleString()}개 중 ${state.modrinthItems.length.toLocaleString()}개 표시 중`
        : "검색 결과 없음";

      if (!state.modrinthItems.length) {
        grid.innerHTML = `<div class="empty-inline">검색 결과가 없습니다. 다른 검색어나 카테고리를 선택해 보세요.</div>`;
        loadMoreWrap.classList.add("hidden");
        return;
      }

      const srv = getActiveServer();
      const mcVer = (srv && srv.mc_version) || "";
      const cardsHtml = newHits
        .map((h) => {
          const cats = (h.categories || [])
            .filter((c) => !["paper", "purpur", "spigot", "bukkit", "folia"].includes(String(c).toLowerCase()))
            .slice(0, 2);
          return `
        <div class="mr-card">
          <div class="mr-top">
            <img class="mr-icon" src="${escapeHtml(h.icon_url || "")}" alt="" onerror="this.style.visibility='hidden'" />
            <div>
              <div class="mr-title">${escapeHtml(h.title)}</div>
              <div class="mr-author">by ${escapeHtml(h.author)} · 다운로드 ${Number(h.downloads || 0).toLocaleString()}</div>
            </div>
          </div>
          <div class="mr-tags">
            ${h.exact_compat && mcVer ? `<span class="badge badge-emerald">MC ${escapeHtml(mcVer)} 호환</span>` : ""}
            ${cats.map((c) => `<span class="badge badge-neutral">${escapeHtml(c)}</span>`).join("")}
          </div>
          <div class="mr-desc">${escapeHtml(h.description)}</div>
          <div class="mr-footer">
            <button class="btn btn-ghost btn-sm mr-open" data-url="${escapeHtml(h.url)}">상세 ↗</button>
            <button class="btn btn-primary btn-sm mr-install" data-pid="${escapeHtml(h.project_id)}" data-title="${escapeHtml(h.title)}">원클릭 설치</button>
          </div>
        </div>`;
        })
        .join("");

      if (append) {
        grid.insertAdjacentHTML("beforeend", cardsHtml);
      } else {
        grid.innerHTML = cardsHtml;
      }

      // Bind buttons on newly rendered cards
      grid.querySelectorAll(".mr-open:not([data-bound])").forEach((b) => {
        b.dataset.bound = "1";
        b.onclick = () => openExternalUrl(b.dataset.url);
      });
      grid.querySelectorAll(".mr-install:not([data-bound])").forEach((b) => {
        b.dataset.bound = "1";
        b.onclick = async () => {
          b.disabled = true;
          b.textContent = "설치 중...";
          try {
            const res = await api(`/api/servers/${state.activeId}/modrinth/install`, {
              method: "POST",
              body: JSON.stringify({ project_id: b.dataset.pid }),
            });
            toast(`${b.dataset.title} (${res.installed.filename}) 설치 완료!`, "success");
            renderInstalledPlugins(res.plugins);
            b.textContent = "설치 완료 ✓";
          } catch (e) {
            toast(e.message, "error");
            b.disabled = false;
            b.textContent = "원클릭 설치";
          }
        };
      });

      if (state.modrinthHasMore) {
        const remaining = Math.max(0, state.modrinthTotal - state.modrinthItems.length);
        const nextBatch = Math.min(state.modrinthLimit, remaining);
        loadMoreBtn.textContent = `＋ 플러그인 ${nextBatch}개 더 불러오기 (남은 결과 ${remaining.toLocaleString()}개)`;
        loadMoreBtn.disabled = false;
        loadMoreWrap.classList.remove("hidden");
      } else {
        loadMoreWrap.classList.add("hidden");
      }
    } catch (e) {
      if (!append) {
        grid.innerHTML = `<div class="empty-inline">검색 오류: ${escapeHtml(e.message)}</div>`;
      } else {
        toast(`추가 불러오기 실패: ${e.message}`, "error");
        loadMoreBtn.disabled = false;
        loadMoreBtn.textContent = "＋ 플러그인 24개 더 불러오기";
      }
    } finally {
      state.modrinthLoading = false;
    }
  }

  // -------------------------------------------------------------------------
  // Backups
  // -------------------------------------------------------------------------

  async function loadBackups() {
    try {
      const data = await api(`/api/servers/${state.activeId}/backups`);
      const list = $("#backups-list");
      const backups = data.backups || [];
      if (!backups.length) {
        list.innerHTML = `<div class="empty-inline">저장된 월드 백업이 아직 없습니다.</div>`;
        return;
      }

      list.innerHTML = backups
        .map(
          (b) => `
        <div class="list-row">
          <div>
            <div class="list-row-title">
              ${escapeHtml(b.note || b.filename)}
              ${b.auto ? '<span class="badge badge-neutral">자동</span>' : '<span class="badge badge-emerald">수동</span>'}
            </div>
            <div class="list-row-sub">
              ${escapeHtml(b.created_at.replace("T", " "))} · ${formatBytes(b.size)}
              ${b.worlds && b.worlds.length ? ` · 월드: ${escapeHtml(b.worlds.join(", "))}` : ""}
            </div>
          </div>
          <div class="list-row-actions">
            <button class="btn btn-secondary btn-sm bk-restore" data-id="${escapeHtml(b.id)}">복원</button>
            <a class="btn btn-ghost btn-sm" href="/api/servers/${state.activeId}/backups/${encodeURIComponent(b.id)}/download" download>다운로드</a>
            <button class="btn btn-ghost-danger btn-sm bk-del" data-id="${escapeHtml(b.id)}">삭제</button>
          </div>
        </div>`
        )
        .join("");

      list.querySelectorAll(".bk-restore").forEach((btn) => {
        btn.onclick = async () => {
          const ok = await confirmModal(
            "월드 백업 복원",
            "현재 월드 폴더를 선택한 백업 시점으로 덮어씁니다. 계속하시겠습니까? (서버가 정지된 상태여야 합니다)",
            "복원 실행",
            true
          );
          if (!ok) return;
          try {
            const res = await api(`/api/servers/${state.activeId}/backups/${encodeURIComponent(btn.dataset.id)}/restore`, {
              method: "POST",
            });
            toast(`백업 복원 완료! (${res.worlds.join(", ")})`, "success");
          } catch (e) {
            toast(e.message, "error");
          }
        };
      });

      list.querySelectorAll(".bk-del").forEach((btn) => {
        btn.onclick = async () => {
          const ok = await confirmModal("백업 삭제", "이 백업 파일을 영구 삭제하시겠습니까?", "삭제", true);
          if (!ok) return;
          try {
            await api(`/api/servers/${state.activeId}/backups/${encodeURIComponent(btn.dataset.id)}`, {
              method: "DELETE",
            });
            toast("백업을 삭제했습니다.", "success");
            loadBackups();
          } catch (e) {
            toast(e.message, "error");
          }
        };
      });
    } catch (e) {
      toast(e.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // Network / Port Forwarding Helper
  // -------------------------------------------------------------------------

  async function loadNetworkTab() {
    const srv = getActiveServer();
    const port = (srv && srv.port) || 25565;
    $("#net-port").textContent = String(port);
    try {
      const [diag, sec, mk] = await Promise.all([
        api(`/api/network/diagnostics?port=${port}`),
        api(`/api/servers/${state.activeId}/security-check`),
        api(`/api/servers/${state.activeId}/minekube`),
      ]);
      renderSecurityChecklist(sec);
      renderMinekubeState(mk);

      $("#net-local-ip").textContent = diag.local_ip || "-";
      $("#net-public-ip").textContent = diag.public_ip || "조회 실패";
      $("#net-gateway").textContent = diag.gateway_ip || "감지 안 됨";
      state.routerUrl = diag.router_url || "";
      $("#btn-open-router").classList.toggle("hidden", !state.routerUrl);

      const fwBadge = $("#net-fw-badge");
      const allowed = !!(diag.firewall && diag.firewall.allowed);
      if (allowed) {
        fwBadge.textContent = "TCP 허용됨";
        fwBadge.className = "badge badge-emerald";
      } else {
        fwBadge.textContent = "규칙 미등록";
        fwBadge.className = "badge badge-amber";
      }
      $("#btn-remove-fw").classList.toggle("hidden", !allowed);
    } catch (e) {
      toast(e.message, "error");
    }
  }

  function renderMinekubeState(mk) {
    if (!mk) return;
    state.minekubeAddress = mk.address || "";
    const badge = $("#mk-status-badge");
    if (mk.installed && mk.enabled) {
      badge.textContent = mk.address ? "연결 준비됨" : "설치됨 (서버 시작 시 주소 발급)";
      badge.className = "badge badge-emerald";
    } else if (mk.installed) {
      badge.textContent = "비활성화됨";
      badge.className = "badge badge-amber";
    } else {
      badge.textContent = "미설치";
      badge.className = "badge badge-neutral";
    }

    const verBadge = $("#mk-ver-badge");
    const upBanner = $("#mk-update-banner");
    if (mk.installed && mk.installed_version) {
      verBadge.classList.remove("hidden");
      if (mk.update_available && mk.latest_version) {
        verBadge.textContent = `업데이트 있음 (${mk.installed_version} → ${mk.latest_version})`;
        verBadge.className = "badge badge-amber";
        const mcText = (mk.latest_mc_versions || []).slice(0, 4).join(", ");
        upBanner.textContent = `Minekube Connect 새 버전(${mk.latest_version}, ${mk.latest_date || "최신"})이 출시되었습니다!${mcText ? ` 지원 MC: ${mcText}` : ""} 오른쪽 버튼을 눌러 바로 업데이트할 수 있습니다.`;
        upBanner.classList.remove("hidden");
      } else {
        verBadge.textContent = `v${mk.installed_version} (최신)`;
        verBadge.className = "badge badge-neutral";
        upBanner.classList.add("hidden");
      }
    } else {
      verBadge.classList.add("hidden");
      upBanner.classList.add("hidden");
    }

    $("#btn-mk-install").textContent = !mk.installed
      ? "Minekube 원클릭 설치"
      : mk.update_available
      ? `Minekube 업데이트 (${mk.latest_version})`
      : "최신 버전 재설치";
    $("#btn-mk-remove").classList.toggle("hidden", !mk.installed);

    if (mk.endpoint && document.activeElement !== $("#mk-endpoint-input")) {
      $("#mk-endpoint-input").value = mk.endpoint;
    }
    $("#mk-addr-box").classList.toggle("hidden", !state.minekubeAddress);
    if (state.minekubeAddress) {
      $("#mk-addr-text").textContent = state.minekubeAddress;
      const srv = getActiveServer();
      if (srv && !srv.minekube_address) {
        srv.minekube_address = state.minekubeAddress;
        renderServerHeader(srv);
      }
    }
  }

  function renderSecurityChecklist(sec) {
    if (!sec) return;
    const badge = $("#sec-overall-badge");
    if (sec.overall === "safe") {
      badge.textContent = "안전";
      badge.className = "badge badge-emerald";
    } else if (sec.overall === "danger") {
      badge.textContent = "위험 설정 감지";
      badge.className = "badge badge-red";
    } else {
      badge.textContent = "권장 설정 확인 필요";
      badge.className = "badge badge-amber";
    }
    $("#btn-security-fix").classList.toggle("hidden", !sec.needs_quick_fix);

    const statusBadge = (c) => {
      if (c.ok) return '<span class="badge badge-emerald">양호</span>';
      if (c.severity === "danger") return '<span class="badge badge-red">위험</span>';
      if (c.severity === "warn") return '<span class="badge badge-amber">주의</span>';
      return '<span class="badge badge-neutral">참고</span>';
    };

    $("#security-checks-list").innerHTML = (sec.checks || [])
      .map(
        (c) => `
      <div class="sec-item ${c.severity}">
        <div class="sec-item-top">
          <span>${escapeHtml(c.label)}</span>
          ${statusBadge(c)}
        </div>
        <div class="sec-item-desc">${escapeHtml(c.detail)}</div>
      </div>`
      )
      .join("");
  }

  // -------------------------------------------------------------------------
  // Creation Wizard
  // -------------------------------------------------------------------------

  function openWizard() {
    state.wizardStep = 1;
    state.wizardCreating = false;
    $("#wiz-progress-wrap").classList.add("hidden");
    $("#btn-wiz-create").disabled = false;
    $("#btn-wiz-create").textContent = "서버 생성 및 다운로드 시작";
    updateWizardUI();
    $("#wizard-modal").classList.remove("hidden");
    loadWizardVersions();
  }

  function closeWizard() {
    if (state.wizardCreating) return;
    $("#wizard-modal").classList.add("hidden");
  }

  function getSelectedWizardSoftware() {
    const checked = document.querySelector('input[name="wiz-software"]:checked');
    return checked ? checked.value : "paper";
  }

  async function loadWizardVersions() {
    const soft = getSelectedWizardSoftware();
    const exp = $("#wiz-experimental").checked;
    const sel = $("#wiz-version");
    sel.innerHTML = `<option value="">${soft.toUpperCase()} 버전 목록 불러오는 중...</option>`;
    try {
      const data = await api(`/api/downloads/${soft}/versions?include_experimental=${exp}`);
      const vers = data.versions || [];
      if (!vers.length) {
        sel.innerHTML = `<option value="">사용 가능한 버전이 없습니다</option>`;
        return;
      }
      sel.innerHTML = vers
        .map(
          (v, i) =>
            `<option value="${escapeHtml(v.version)}">${escapeHtml(v.version)}${i === 0 ? " (최신)" : ""}${v.stable ? "" : " [테스트]"}</option>`
        )
        .join("");
    } catch (e) {
      sel.innerHTML = `<option value="">불러오기 실패</option>`;
      toast(`버전 목록 조회 실패: ${e.message}`, "error");
    }
  }

  function updateWizardUI() {
    const step = state.wizardStep;
    $$(".wstep").forEach((el) => {
      const n = Number(el.dataset.wstep);
      el.classList.toggle("active", n === step);
      el.classList.toggle("done", n < step);
    });
    for (let i = 1; i <= 3; i++) {
      $(`#wstep-${i}`).classList.toggle("hidden", i !== step);
    }
    $("#btn-wiz-prev").classList.toggle("hidden", step === 1);
    $("#btn-wiz-next").classList.toggle("hidden", step === 3);
    $("#btn-wiz-create").classList.toggle("hidden", step !== 3);

    if (step === 3) {
      const soft = getSelectedWizardSoftware().toUpperCase();
      const ver = $("#wiz-version").value || "-";
      const name = $("#wiz-name").value.trim() || "나의 마인크래프트 서버";
      const port = $("#wiz-port").value || "25565";
      const ram = Number($("#wiz-ram").value);
      const aikar = $("#wiz-aikar").checked ? "사용 (권장)" : "사용 안 함";
      $("#wiz-summary").innerHTML = `
        <div class="summary-item"><span>서버 이름</span><strong>${escapeHtml(name)}</strong></div>
        <div class="summary-item"><span>소프트웨어 &amp; 버전</span><strong>${soft} ${escapeHtml(ver)}</strong></div>
        <div class="summary-item"><span>할당 메모리 (RAM)</span><strong>${ram.toLocaleString()} MB (${(ram / 1024).toFixed(1)} GB)</strong></div>
        <div class="summary-item"><span>접속 포트 / 최적화</span><strong>:${escapeHtml(port)} · Aikar ${aikar}</strong></div>
      `;
    }
  }

  async function submitCreateServer() {
    if (!$("#wiz-eula").checked) {
      toast("Mojang EULA에 동의해야 서버를 생성할 수 있습니다.", "error");
      return;
    }
    const ver = $("#wiz-version").value;
    if (!ver) {
      toast("마인크래프트 버전을 선택해 주세요.", "error");
      return;
    }

    state.wizardCreating = true;
    $("#btn-wiz-create").disabled = true;
    $("#btn-wiz-prev").disabled = true;
    $("#wiz-progress-wrap").classList.remove("hidden");
    $("#wiz-progress-bar").style.width = "5%";
    $("#wiz-progress-pct").textContent = "5%";
    $("#wiz-progress-stage").textContent = "생성 작업 요청 중...";

    try {
      const payload = {
        name: $("#wiz-name").value.trim() || "나의 마인크래프트 서버",
        software: getSelectedWizardSoftware(),
        mc_version: ver,
        ram_mb: Number($("#wiz-ram").value),
        port: Number($("#wiz-port").value) || 25565,
        motd: $("#wiz-motd").value.trim() || "MCServer Studio Server",
        use_aikar_flags: $("#wiz-aikar").checked,
        accept_eula: true,
      };
      const task = await api("/api/servers", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      // Poll creation task progress
      const poll = async () => {
        const st = await api(`/api/tasks/${task.task_id}`);
        $("#wiz-progress-stage").textContent = st.stage || "진행 중...";
        $("#wiz-progress-bar").style.width = `${st.progress || 0}%`;
        $("#wiz-progress-pct").textContent = `${st.progress || 0}%`;

        if (st.status === "completed") {
          state.wizardCreating = false;
          $("#btn-wiz-prev").disabled = false;
          $("#wizard-modal").classList.add("hidden");
          toast("서버가 성공적으로 생성되었습니다!", "success");
          await loadServers(st.server_id);
          switchTab("dashboard");
        } else if (st.status === "failed") {
          state.wizardCreating = false;
          $("#btn-wiz-create").disabled = false;
          $("#btn-wiz-prev").disabled = false;
          toast(`서버 생성 실패: ${st.error}`, "error");
        } else {
          setTimeout(poll, 450);
        }
      };
      poll();
    } catch (e) {
      state.wizardCreating = false;
      $("#btn-wiz-create").disabled = false;
      $("#btn-wiz-prev").disabled = false;
      toast(e.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // Event Wiring
  // -------------------------------------------------------------------------

  function bindEvents() {
    // Guide modal
    $("#btn-open-guide").onclick = () => $("#guide-modal").classList.remove("hidden");
    $("#btn-close-guide").onclick = () => $("#guide-modal").classList.add("hidden");
    $("#btn-guide-ok").onclick = () => $("#guide-modal").classList.add("hidden");

    // Wizard
    $("#btn-download-java").onclick = () =>
      openExternalUrl("https://adoptium.net/temurin/releases/?version=21&os=windows&arch=x64");
    $("#btn-open-wizard").onclick = openWizard;
    $("#btn-empty-create").onclick = openWizard;
    $("#btn-close-wizard").onclick = closeWizard;
    $("#link-eula").onclick = (e) => {
      e.preventDefault();
      openExternalUrl("https://www.minecraft.net/en-us/eula");
    };

    $$(".soft-card").forEach((card) => {
      card.onclick = () => {
        $$(".soft-card").forEach((c) => c.classList.remove("selected"));
        card.classList.add("selected");
        card.querySelector("input").checked = true;
        loadWizardVersions();
      };
    });
    $("#wiz-experimental").onchange = loadWizardVersions;
    $("#wiz-ram").oninput = () => updateRamDisplay("#wiz-ram", "#wiz-ram-display", "#wiz-ram-hint");
    $("#cfg-ram").oninput = () => updateRamDisplay("#cfg-ram", "#cfg-ram-display", "#cfg-ram-hint");

    $("#btn-wiz-prev").onclick = () => {
      if (state.wizardStep > 1) {
        state.wizardStep--;
        updateWizardUI();
      }
    };
    $("#btn-wiz-next").onclick = () => {
      if (state.wizardStep === 1 && !$("#wiz-version").value) {
        toast("버전을 선택해 주세요.", "error");
        return;
      }
      if (state.wizardStep < 3) {
        state.wizardStep++;
        updateWizardUI();
      }
    };
    $("#btn-wiz-create").onclick = submitCreateServer;

    // Header actions
    $("#btn-copy-local").onclick = () => copyText($("#hdr-local-addr").textContent, "로컬 주소");
    $("#btn-copy-lan").onclick = () => copyText($("#hdr-lan-addr").textContent, "LAN 주소");
    $("#btn-copy-minekube-hdr").onclick = () =>
      copyText($("#hdr-minekube-addr").textContent, "Minekube 외부 접속 주소");
    $("#btn-open-folder").onclick = async () => {
      if (!state.activeId) return;
      try {
        await api(`/api/servers/${state.activeId}/open-folder`, { method: "POST" });
      } catch (e) {
        toast(e.message, "error");
      }
    };

    $("#btn-start").onclick = async () => {
      try {
        const srv = await api(`/api/servers/${state.activeId}/start`, { method: "POST" });
        patchServerLocal(srv);
        toast("서버를 시작합니다!", "success");
      } catch (e) {
        toast(e.message, "error");
      }
    };
    $("#btn-stop").onclick = async () => {
      try {
        toast("서버를 안전하게 종료하는 중입니다...", "info");
        const srv = await api(`/api/servers/${state.activeId}/stop`, { method: "POST" });
        patchServerLocal(srv);
      } catch (e) {
        toast(e.message, "error");
      }
    };
    $("#btn-restart").onclick = async () => {
      try {
        toast("서버를 재시작합니다...", "info");
        const srv = await api(`/api/servers/${state.activeId}/restart`, { method: "POST" });
        patchServerLocal(srv);
      } catch (e) {
        toast(e.message, "error");
      }
    };
    $("#btn-kill").onclick = async () => {
      const ok = await confirmModal("서버 강제 종료", "강제 종료하면 저장되지 않은 최근 월드 데이터가 손실될 수 있습니다. 진행할까요?", "강제 종료", true);
      if (!ok) return;
      try {
        const srv = await api(`/api/servers/${state.activeId}/kill`, { method: "POST" });
        patchServerLocal(srv);
      } catch (e) {
        toast(e.message, "error");
      }
    };

    // Main Tabs
    $$(".tab-btn").forEach((btn) => {
      btn.onclick = () => switchTab(btn.dataset.tab);
    });

    // Console
    $("#console-filter").oninput = renderConsoleAll;
    $("#btn-clear-console").onclick = () => {
      $("#console-output").innerHTML = "";
    };
    $$(".quick-commands .chip").forEach((chip) => {
      chip.onclick = () => sendConsoleCommand(chip.dataset.cmd);
    });
    $("#console-form").onsubmit = (e) => {
      e.preventDefault();
      const input = $("#console-input");
      sendConsoleCommand(input.value);
      input.value = "";
    };
    $("#console-input").onkeydown = (e) => {
      if (e.key === "ArrowUp" && state.cmdHistory.length) {
        e.preventDefault();
        state.cmdHistoryIdx = Math.max(0, state.cmdHistoryIdx - 1);
        e.target.value = state.cmdHistory[state.cmdHistoryIdx] || "";
      } else if (e.key === "ArrowDown" && state.cmdHistory.length) {
        e.preventDefault();
        state.cmdHistoryIdx = Math.min(state.cmdHistory.length, state.cmdHistoryIdx + 1);
        e.target.value = state.cmdHistory[state.cmdHistoryIdx] || "";
      }
    };

    // Settings
    $("#btn-save-launcher-cfg").onclick = async () => {
      try {
        const updated = await api(`/api/servers/${state.activeId}/config`, {
          method: "PATCH",
          body: JSON.stringify({
            name: $("#cfg-name").value.trim(),
            ram_mb: Number($("#cfg-ram").value),
            use_aikar_flags: $("#cfg-aikar").checked,
            java_path: $("#cfg-java").value.trim(),
            auto_backup_minutes: Number($("#cfg-autobackup").value),
          }),
        });
        patchServerLocal(updated);
        toast("구동기 설정을 저장했습니다.", "success");
      } catch (e) {
        toast(e.message, "error");
      }
    };

    // Version Switcher
    $("#ver-switch-software").onchange = () => loadVersionSwitcherOptions();
    $("#ver-switch-exp").onchange = () => loadVersionSwitcherOptions();
    $("#btn-change-version").onclick = async () => {
      const srv = getActiveServer();
      if (!srv) return;
      if (srv.status === "running" || srv.status === "starting" || srv.status === "stopping") {
        toast("버전을 변경하려면 먼저 상단의 '■ 정지' 버튼으로 서버를 종료해 주세요.", "error");
        return;
      }
      const soft = $("#ver-switch-software").value;
      const ver = $("#ver-switch-version").value;
      if (!ver) {
        toast("변경할 버전을 선택해 주세요.", "error");
        return;
      }
      const ok = await confirmModal(
        "서버 버전 변경",
        `'${srv.name}' 서버를 ${soft.toUpperCase()} ${ver} 버전으로 변경하시겠습니까?\n기존 월드와 플러그인은 유지됩니다.`,
        "버전 변경 시작",
        false
      );
      if (!ok) return;

      const btn = $("#btn-change-version");
      btn.disabled = true;
      btn.textContent = "변경 중...";
      $("#ver-switch-progress-wrap").classList.remove("hidden");
      $("#ver-switch-bar").style.width = "5%";
      $("#ver-switch-pct").textContent = "5%";
      $("#ver-switch-stage").textContent = "버전 변경 요청 중...";

      try {
        const task = await api(`/api/servers/${srv.id}/change-version`, {
          method: "POST",
          body: JSON.stringify({ software: soft, mc_version: ver }),
        });

        const poll = async () => {
          const st = await api(`/api/tasks/${task.task_id}`);
          $("#ver-switch-stage").textContent = st.stage || "진행 중...";
          $("#ver-switch-bar").style.width = `${st.progress || 0}%`;
          $("#ver-switch-pct").textContent = `${st.progress || 0}%`;

          if (st.status === "completed") {
            btn.disabled = false;
            btn.textContent = "버전 변경 및 다운로드";
            toast(`서버가 ${soft.toUpperCase()} ${ver} 버전으로 변경되었습니다!`, "success");
            await loadServers(srv.id);
            loadVersionSwitcherOptions(ver);
          } else if (st.status === "failed") {
            btn.disabled = false;
            btn.textContent = "버전 변경 및 다운로드";
            toast(`버전 변경 실패: ${st.error}`, "error");
          } else {
            setTimeout(poll, 450);
          }
        };
        poll();
      } catch (e) {
        btn.disabled = false;
        btn.textContent = "버전 변경 및 다운로드";
        toast(e.message, "error");
      }
    };

    $("#props-search").oninput = renderPropertiesFields;
    $("#btn-toggle-raw-props").onclick = () => {
      state.propsRawMode = !state.propsRawMode;
      $("#props-gui-wrap").classList.toggle("hidden", state.propsRawMode);
      $("#props-raw-wrap").classList.toggle("hidden", !state.propsRawMode);
      $("#btn-toggle-raw-props").textContent = state.propsRawMode ? "GUI 편집 모드" : "원문 편집 모드";
    };

    $("#btn-save-props").onclick = async () => {
      try {
        if (state.propsRawMode) {
          state.propsData = await api(`/api/servers/${state.activeId}/properties/raw`, {
            method: "PUT",
            body: JSON.stringify({ content: $("#props-raw-textarea").value }),
          });
        } else {
          const map = {};
          (state.propsData.fields || []).forEach((f) => {
            map[f.key] = String(f.value ?? "");
          });
          state.propsData = await api(`/api/servers/${state.activeId}/properties`, {
            method: "PUT",
            body: JSON.stringify({ properties: map }),
          });
        }
        $("#props-raw-textarea").value = state.propsData.raw || "";
        toast("server.properties를 저장했습니다. (서버 재시작 후 적용)", "success");
        await loadServers(state.activeId);
      } catch (e) {
        toast(e.message, "error");
      }
    };

    $("#btn-delete-server").onclick = async () => {
      const srv = getActiveServer();
      if (!srv) return;
      const ok = await confirmModal(
        "서버 영구 삭제",
        `'${srv.name}' 서버와 월드 폴더를 모두 삭제하시겠습니까? 이 작업은 되돌릴 수 없습니다.`,
        "영구 삭제",
        true
      );
      if (!ok) return;
      try {
        await api(`/api/servers/${srv.id}`, { method: "DELETE" });
        toast("서버를 삭제했습니다.", "success");
        state.activeId = null;
        await loadServers();
      } catch (e) {
        toast(e.message, "error");
      }
    };

    // Players
    $("#btn-refresh-players").onclick = loadPlayers;
    $$("#player-subtabs .pill").forEach((pill) => {
      pill.onclick = () => {
        state.playerSubtab = pill.dataset.subtab;
        renderPlayers();
      };
    });
    $("#player-add-form").onsubmit = (e) => {
      e.preventDefault();
      const name = $("#player-add-name").value.trim();
      const reason = $("#player-add-reason").value.trim();
      if (!name) return;
      const action =
        state.playerSubtab === "ops"
          ? "op"
          : state.playerSubtab === "whitelist"
          ? "whitelist_add"
          : "ban";
      runPlayerAction(name, action, reason);
      $("#player-add-name").value = "";
      $("#player-add-reason").value = "";
    };
    $("#chk-whitelist-enabled").onchange = async (e) => {
      try {
        await api(`/api/servers/${state.activeId}/players/whitelist-toggle`, {
          method: "POST",
          body: JSON.stringify({ enabled: e.target.checked }),
        });
        toast(`화이트리스트를 ${e.target.checked ? "활성화" : "비활성화"}했습니다.`, "success");
      } catch (err) {
        toast(err.message, "error");
        loadPlayers();
      }
    };

    // Plugins
    $$("[data-plugintab]").forEach((btn) => {
      btn.onclick = () => {
        state.pluginSubtab = btn.dataset.plugintab;
        $$("[data-plugintab]").forEach((b) => b.classList.toggle("active", b === btn));
        $("#plugin-view-installed").classList.toggle("hidden", state.pluginSubtab !== "installed");
        $("#plugin-view-modrinth").classList.toggle("hidden", state.pluginSubtab !== "modrinth");
        if (state.pluginSubtab === "modrinth" && state.modrinthLoadedFor !== state.activeId) {
          searchModrinth();
        }
      };
    });

    $("#btn-check-plugin-updates").onclick = () => checkAllPluginUpdates(true);
    $("#btn-update-all-plugins").onclick = async () => {
      const btn = $("#btn-update-all-plugins");
      btn.disabled = true;
      btn.textContent = "일괄 업데이트 중...";
      const entries = Object.entries(state.pluginUpdates).filter(([, info]) => info && info.update_available);
      for (const [fn, info] of entries) {
        await updateSinglePlugin(fn, info);
      }
      btn.disabled = false;
      btn.textContent = "모두 업데이트";
    };

    const dz = $("#plugin-dropzone");
    const fi = $("#plugin-file-input");
    dz.onclick = () => fi.click();
    fi.onchange = () => {
      if (fi.files && fi.files.length) uploadPluginFiles(Array.from(fi.files));
      fi.value = "";
    };
    dz.ondragover = (e) => {
      e.preventDefault();
      dz.classList.add("dragover");
    };
    dz.ondragleave = () => dz.classList.remove("dragover");
    dz.ondrop = (e) => {
      e.preventDefault();
      dz.classList.remove("dragover");
      if (e.dataTransfer.files && e.dataTransfer.files.length) {
        uploadPluginFiles(Array.from(e.dataTransfer.files));
      }
    };

    $("#modrinth-search-form").onsubmit = (e) => {
      e.preventDefault();
      searchModrinth(false);
    };
    $("#modrinth-sort").onchange = () => searchModrinth(false);
    $("#modrinth-ver-filter").onchange = () => searchModrinth(false);
    $$("#modrinth-categories .pill").forEach((btn) => {
      btn.onclick = () => {
        state.modrinthCategory = btn.dataset.mrcat;
        $$("#modrinth-categories .pill").forEach((b) => b.classList.toggle("active", b === btn));
        searchModrinth(false);
      };
    });
    $("#btn-modrinth-loadmore").onclick = () => searchModrinth(true);

    // Backups
    $("#btn-refresh-backups").onclick = loadBackups;
    $("#backup-create-form").onsubmit = async (e) => {
      e.preventDefault();
      const btn = $("#btn-create-backup");
      btn.disabled = true;
      btn.textContent = "백업 압축 중...";
      try {
        await api(`/api/servers/${state.activeId}/backups`, {
          method: "POST",
          body: JSON.stringify({ note: $("#backup-note-input").value.trim() }),
        });
        $("#backup-note-input").value = "";
        toast("월드 백업이 완료되었습니다!", "success");
        loadBackups();
      } catch (err) {
        toast(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "지금 백업하기";
      }
    };

    // Network
    $("#btn-refresh-net").onclick = loadNetworkTab;
    $("#btn-security-fix").onclick = async () => {
      try {
        const res = await api(`/api/servers/${state.activeId}/security-fix`, { method: "POST" });
        renderSecurityChecklist(res.security);
        toast(res.message, "success");
      } catch (e) {
        toast(e.message, "error");
      }
    };
    $("#btn-open-router").onclick = () => {
      if (state.routerUrl) openExternalUrl(state.routerUrl);
    };

    // Minekube Connect
    $("#btn-mk-check-update").onclick = async () => {
      const btn = $("#btn-mk-check-update");
      btn.disabled = true;
      btn.textContent = "확인 중...";
      try {
        const mk = await api(`/api/servers/${state.activeId}/minekube?check_update=true&force=true`);
        renderMinekubeState(mk);
        if (mk.update_available) {
          toast(`Minekube Connect 업데이트 발견! (${mk.installed_version} → ${mk.latest_version})`, "info");
        } else {
          toast(`Minekube Connect가 최신 버전(${mk.latest_version || mk.installed_version})입니다.`, "success");
        }
      } catch (e) {
        toast(e.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "🔄 업데이트 확인";
      }
    };
    $("#btn-mk-install").onclick = async () => {
      const btn = $("#btn-mk-install");
      btn.disabled = true;
      btn.textContent = "다운로드 및 설치 중...";
      try {
        const res = await api(`/api/servers/${state.activeId}/minekube/install`, { method: "POST" });
        renderMinekubeState(res.minekube);
        toast("Minekube Connect 설치 완료! 서버를 시작(또는 재시작)하면 외부 주소가 발급됩니다.", "success");
      } catch (e) {
        toast(e.message, "error");
      } finally {
        btn.disabled = false;
      }
    };
    $("#btn-mk-remove").onclick = async () => {
      const ok = await confirmModal("Minekube Connect 제거", "Minekube Connect 플러그인을 삭제하시겠습니까?", "제거", true);
      if (!ok) return;
      try {
        const res = await api(`/api/servers/${state.activeId}/minekube`, { method: "DELETE" });
        renderMinekubeState(res.minekube);
        toast("Minekube Connect 플러그인을 제거했습니다.", "info");
      } catch (e) {
        toast(e.message, "error");
      }
    };
    $("#mk-endpoint-form").onsubmit = async (e) => {
      e.preventDefault();
      const val = $("#mk-endpoint-input").value.trim();
      if (!val) {
        toast("원하는 영문 주소 이름을 입력해 주세요. (예: my-server)", "error");
        return;
      }
      try {
        const res = await api(`/api/servers/${state.activeId}/minekube/endpoint`, {
          method: "PUT",
          body: JSON.stringify({ endpoint: val }),
        });
        renderMinekubeState(res.minekube);
        toast(`고정 주소 저장 완료: ${res.minekube.address} (서버 재시작 후 적용)`, "success");
      } catch (err) {
        toast(err.message, "error");
      }
    };
    $("#btn-copy-mk-addr").onclick = () => {
      if (state.minekubeAddress) copyText(state.minekubeAddress, "Minekube 외부 접속 주소");
    };

    $("#btn-upnp-add").onclick = async () => {
      const srv = getActiveServer();
      const port = (srv && srv.port) || 25565;
      const box = $("#upnp-result-box");
      box.className = "result-note";
      box.textContent = "공유기 UPnP 탐색 및 포트 개방 시도 중...";
      box.classList.remove("hidden");
      try {
        const res = await api("/api/network/upnp/add", {
          method: "POST",
          body: JSON.stringify({ port }),
        });
        box.className = "result-note ok";
        box.textContent = `${res.message} 외부 접속 주소: ${res.address}`;
        toast("UPnP 포트 개방 성공!", "success");
      } catch (e) {
        box.className = "result-note err";
        box.textContent = e.message;
        toast("UPnP 자동 개방 실패", "error");
      }
    };

    $("#btn-upnp-remove").onclick = async () => {
      const srv = getActiveServer();
      const port = (srv && srv.port) || 25565;
      const box = $("#upnp-result-box");
      try {
        const res = await api("/api/network/upnp/remove", {
          method: "POST",
          body: JSON.stringify({ port }),
        });
        box.className = "result-note ok";
        box.textContent = res.message;
        box.classList.remove("hidden");
        toast("UPnP 포트 개방을 해제했습니다.", "info");
      } catch (e) {
        box.className = "result-note err";
        box.textContent = e.message;
        box.classList.remove("hidden");
      }
    };

    $("#btn-allow-fw").onclick = async () => {
      const srv = getActiveServer();
      const port = (srv && srv.port) || 25565;
      try {
        toast("Windows 관리자 권한 승인 창에서 '예'를 눌러주세요.", "info");
        const res = await api("/api/network/firewall/allow", {
          method: "POST",
          body: JSON.stringify({ port }),
        });
        toast(res.message, "success");
        loadNetworkTab();
      } catch (e) {
        toast(e.message, "error");
      }
    };

    $("#btn-remove-fw").onclick = async () => {
      const srv = getActiveServer();
      const port = (srv && srv.port) || 25565;
      try {
        toast("Windows 관리자 권한 승인 창에서 '예'를 눌러주세요.", "info");
        const res = await api("/api/network/firewall/remove", {
          method: "POST",
          body: JSON.stringify({ port }),
        });
        toast(res.message, "info");
        loadNetworkTab();
      } catch (e) {
        toast(e.message, "error");
      }
    };
  }

  // -------------------------------------------------------------------------
  // Boot
  // -------------------------------------------------------------------------

  async function init() {
    bindEvents();
    await loadSystemInfo();
    await loadServers();
  }

  init();
})();
