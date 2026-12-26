(() => {
  const STATUS_LABELS = {
    idle: "AGUARDANDO",
    listening: "ESCUTANDO",
    thinking: "PENSANDO",
    searching: "PESQUISANDO",
    executing: "EXECUTANDO",
    responding: "RESPONDENDO",
    offline: "DESCONECTADO",
  };

  const EVENT_LABELS = {
    "agent.connected": "PC Principal conectado",
    "agent.disconnected": "PC Principal desconectado",
    "agent.replaced": "Sessão do PC substituída",
    "ping.ok": "Ping respondido",
    "command.ok": "Comando concluído",
    "command.error": "Comando recusado/falhou",
    "command.timeout": "Timeout de comando",
    "auth.invalid_signature": "Tentativa com token inválido",
    "auth.agent_denied": "ID de agente não autorizado",
    "auth.ip_blocked": "IP externo bloqueado",
    "auth.timeout": "Timeout na autenticação",
    "approval.requested": "Aguardando autorização",
    "approval.approved": "Ação autorizada por você",
    "approval.denied": "Ação negada por você",
  };

  const body = document.body;
  const pcDot = document.getElementById("pc-dot");
  const pcChipText = document.getElementById("pc-chip-text");
  const micChip = document.getElementById("mic-chip");
  const micDot = document.getElementById("mic-dot");
  const micChipText = document.getElementById("mic-chip-text");
  const micBarFill = document.getElementById("mic-bar-fill");
  const liveHearingEl = document.getElementById("live-hearing");
  const hudToggle = document.getElementById("hud-toggle");
  const pcChip = document.getElementById("pc-chip");
  const coreButton = document.getElementById("core-button");
  const coreStateBadge = document.getElementById("core-state-badge");
  const activityText = document.getElementById("activity-text");
  const activityDetail = document.getElementById("activity-detail");

  const agentStatusPill = document.getElementById("agent-status-pill");
  const agentIdEl = document.getElementById("agent-id");
  const agentRttEl = document.getElementById("agent-rtt");
  const agentIpEl = document.getElementById("agent-ip");
  const agentMetaEl = document.getElementById("agent-meta");
  const lanUrlEl = document.getElementById("lan-url");
  const hostProtoEl = document.getElementById("host-proto");
  const hostMetaEl = document.getElementById("host-meta");
  const wsLinkPill = document.getElementById("ws-link-pill");
  const eventFeed = document.getElementById("event-feed");
  const toastEl = document.getElementById("toast");

  const btnSelfTest = document.getElementById("btn-selftest");
  const btnPing = document.getElementById("btn-ping");
  const btnSysInfo = document.getElementById("btn-sysinfo");
  const btnApps = document.getElementById("btn-apps");
  const btnInfo = document.getElementById("btn-info");
  const btnEmergency = document.getElementById("btn-emergency");
  const btnCopyUrl = document.getElementById("btn-copy-url");
  const btnCopyToken = document.getElementById("btn-copy-token");
  const brainInput = document.getElementById("brain-input");
  const btnBrainSend = document.getElementById("btn-brain-send");
  const chatHistoryEl = document.getElementById("chat-history");
  const quickUrlInput = document.getElementById("quick-url");
  const urlBgToggle = document.getElementById("url-bg-toggle");
  const btnOpenUrl = document.getElementById("btn-open-url");
  const appSearchInput = document.getElementById("app-search-input");
  const btnAppsScan = document.getElementById("btn-apps-scan");
  const appsSummaryEl = document.getElementById("apps-summary");
  const discoveredAppsListEl = document.getElementById("discovered-apps-list");
  const approvalModal = document.getElementById("approval-modal");
  const approvalTitle = document.getElementById("approval-title");
  const approvalReason = document.getElementById("approval-reason");
  const approvalMeta = document.getElementById("approval-meta");
  const btnApprove = document.getElementById("btn-approve");
  const btnDeny = document.getElementById("btn-deny");
  const btnVoiceToggle = document.getElementById("btn-voice-toggle");
  const btnVoiceTest = document.getElementById("btn-voice-test");
  const btnVoiceStop = document.getElementById("btn-voice-stop");
  const voiceTargetSelect = document.getElementById("voice-target");
  const voiceInputSelect = document.getElementById("voice-input-device");
  const voicePcOutputSelect = document.getElementById("voice-pc-output-device");
  const voiceNameSelect = document.getElementById("voice-name");
  const voiceVolumeInput = document.getElementById("voice-volume");
  const voiceSpeedInput = document.getElementById("voice-speed");
  const btnMemoryRefresh = document.getElementById("btn-memory-refresh");
  const btnMemoryPrune = document.getElementById("btn-memory-prune");
  const memoryListEl = document.getElementById("memory-list");
  const memoryStatsLabel = document.getElementById("memory-stats-label");
  const remindersListEl = document.getElementById("reminders-list");
  const healthHostRamEl = document.getElementById("health-host-ram");
  const healthHostCpuEl = document.getElementById("health-host-cpu");
  const healthJarvisRamEl = document.getElementById("health-jarvis-ram");
  const healthExtraEl = document.getElementById("health-extra");
  const btnHealthRefresh = document.getElementById("btn-health-refresh");
  const btnOptimizeRam = document.getElementById("btn-optimize-ram");

  let activeAgents = [];
  let recentEvents = [];
  let currentApprovals = [];
  let voiceListening = false;
  let hearingFadeTimer = null;
  let currentLanUrl = "ws://127.0.0.1:8765/ws/agent";
  let socket = null;
  let toastTimer = null;

  function showToast(msg) {
    toastEl.textContent = msg;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("show"), 2600);
  }

  function setHudOpen(open) {
    body.classList.toggle("hud-open", open);
    const label = hudToggle.querySelector(".hud-toggle-label");
    if (label) label.textContent = open ? "MINIMIZAR" : "PAINEL";
  }

  function toggleHud() {
    setHudOpen(!body.classList.contains("hud-open"));
  }

  function applyState(state) {
    const status = STATUS_LABELS[state?.status] ? state.status : "idle";
    body.classList.remove(
      "status-idle",
      "status-listening",
      "status-thinking",
      "status-searching",
      "status-executing",
      "status-responding",
      "status-offline"
    );
    body.classList.add(`status-${status}`);
    coreStateBadge.textContent = STATUS_LABELS[status];
    activityText.textContent = state?.activity || "";
    activityDetail.textContent = state?.detail || "";
  }

  function renderAgents(agents) {
    activeAgents = Array.isArray(agents) ? agents : [];
    const primary = activeAgents[0];

    if (!primary) {
      pcDot.classList.remove("online");
      pcChipText.textContent = "PC OFFLINE";
      agentStatusPill.textContent = "OFFLINE";
      agentStatusPill.className = "pill pill-offline";
      agentIdEl.textContent = "—";
      agentRttEl.textContent = "—";
      agentIpEl.textContent = "—";
      agentMetaEl.textContent = "Aguardando conexão do JARVIS-PCAgent.exe...";
      return;
    }

    pcDot.classList.add("online");
    const rttTxt = primary.last_rtt_ms != null ? `${primary.last_rtt_ms} ms` : "ativo";
    pcChipText.textContent = `PC ONLINE · ${rttTxt}`;
    agentStatusPill.textContent = "ONLINE";
    agentStatusPill.className = "pill pill-online";
    agentIdEl.textContent = primary.agent_id;
    agentRttEl.textContent = primary.last_rtt_ms != null ? `${primary.last_rtt_ms} ms` : "—";
    agentIpEl.textContent = primary.remote_ip || "—";

    const hostName = primary.metadata?.hostname || "Windows";
    const ver = primary.metadata?.agent_version || "?";
    agentMetaEl.textContent = `${hostName} · agente v${ver} · IA/GPU desligadas no PC`;
  }

  function formatEventTime(iso) {
    try {
      const d = new Date(iso);
      return d.toLocaleTimeString("pt-BR", { hour12: false });
    } catch {
      return "--:--:--";
    }
  }

  function describeEvent(ev) {
    const label = EVENT_LABELS[ev.type] || ev.type;
    const d = ev.details || {};
    const extras = [];
    if (ev.agent_id) extras.push(ev.agent_id);
    if (d.action) extras.push(d.action);
    if (d.rtt_ms != null) extras.push(`${d.rtt_ms} ms`);
    if (d.remote_ip) extras.push(d.remote_ip);
    return extras.length ? `${label} · ${extras.join(" · ")}` : label;
  }

  function renderEvents(events) {
    recentEvents = Array.isArray(events) ? events.slice(-30) : [];
    eventFeed.innerHTML = "";

    if (!recentEvents.length) {
      const empty = document.createElement("li");
      empty.className = "event-empty";
      empty.textContent = "Nenhuma atividade registrada ainda.";
      eventFeed.appendChild(empty);
      return;
    }

    for (let i = recentEvents.length - 1; i >= 0; i--) {
      const ev = recentEvents[i];
      const li = document.createElement("li");
      li.className = "event-item";
      if (ev.type.includes("error") || ev.type.includes("denied") || ev.type.includes("blocked") || ev.type.includes("invalid") || ev.type.includes("timeout")) {
        li.classList.add("is-error");
      } else if (ev.type.endsWith(".ok") || ev.type === "agent.connected") {
        li.classList.add("is-ok");
      }

      const timeSpan = document.createElement("span");
      timeSpan.className = "event-time";
      timeSpan.textContent = formatEventTime(ev.timestamp);

      const msgSpan = document.createElement("span");
      msgSpan.className = "event-msg";
      msgSpan.textContent = describeEvent(ev);
      msgSpan.title = msgSpan.textContent;

      li.append(timeSpan, msgSpan);
      eventFeed.appendChild(li);
    }
  }

  function applySnapshot(snapshot) {
    if (!snapshot) return;
    if (snapshot.state) applyState(snapshot.state);
    renderAgents(snapshot.agents);
    renderEvents(snapshot.recent_events);
    renderApprovals(snapshot.pending_approvals || []);
    if (snapshot.voice) applyVoiceStatus(snapshot.voice);

    if (snapshot.protocol_version) {
      hostProtoEl.textContent = `v${snapshot.protocol_version}`;
    }
    if (Array.isArray(snapshot.lan_urls) && snapshot.lan_urls.length) {
      currentLanUrl = snapshot.lan_urls[0];
    } else {
      currentLanUrl = `ws://127.0.0.1:${snapshot.port || 8765}/ws/agent`;
    }
    lanUrlEl.textContent = currentLanUrl;
    hostMetaEl.textContent = `Host ativo · TLS ${snapshot.tls_enabled ? "ligado" : "opcional"} · API restrita ao notebook`;
  }

  async function postJson(url, payload) {
    const resp = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Jarvis-UI": "1" },
      body: payload ? JSON.stringify(payload) : undefined,
    });
    const data = await resp.json().catch(() => ({}));
    return { ok: resp.ok, status: resp.status, data };
  }

  async function runSelfTest() {
    setHudOpen(true);
    const res = await postJson("/api/pc/self-test");
    if (res.ok) {
      showToast(`Comunicação OK (${res.data.ping.rtt_ms} ms)`);
    } else {
      showToast(res.data.message || "PC Principal não conectado.");
    }
  }

  async function runPing() {
    const target = activeAgents[0]?.agent_id;
    if (!target) {
      showToast("Nenhum PC Principal conectado.");
      return;
    }
    const res = await postJson(`/api/agents/${encodeURIComponent(target)}/ping`);
    if (res.ok) showToast(`Ping ${target}: ${res.data.rtt_ms} ms`);
    else showToast(res.data.message || "Falha no ping.");
  }

  async function runAgentInfo() {
    const target = activeAgents[0]?.agent_id;
    if (!target) {
      showToast("Nenhum PC Principal conectado.");
      return;
    }
    const res = await postJson(`/api/agents/${encodeURIComponent(target)}/command`, { action: "agent.info" });
    if (res.ok) {
      const d = res.data.data;
      showToast(`${d.hostname} · v${d.agent_version} · IA=${d.ai_loaded ? "sim" : "não"} · GPU=${d.gpu_used ? "sim" : "não"}`);
    } else {
      showToast(res.data.message || "Falha ao consultar informações.");
    }
  }

  async function copyText(text, label) {
    try {
      await navigator.clipboard.writeText(text);
      showToast(`${label} copiado!`);
    } catch {
      showToast("Não foi possível copiar automaticamente.");
    }
  }

  async function runSystemInfo() {
    const target = activeAgents[0]?.agent_id;
    if (!target) {
      showToast("Nenhum PC Principal conectado.");
      return;
    }
    const resp = await fetch(`/api/agents/${encodeURIComponent(target)}/system-info`);
    const data = await resp.json().catch(() => ({}));
    if (resp.ok) {
      const d = data.data;
      showToast(`CPU ${d.cpu.percent}% · RAM ${d.memory.used_gb}/${d.memory.total_gb} GB (${d.memory.percent}%) · ${d.hostname}`);
    } else {
      showToast(data.message || "Falha ao ler sistema.");
    }
  }

  async function runListApps() {
    const target = activeAgents[0]?.agent_id;
    if (!target) {
      showToast("Nenhum PC Principal conectado.");
      return;
    }
    const resp = await fetch(`/api/agents/${encodeURIComponent(target)}/apps`);
    const data = await resp.json().catch(() => ({}));
    if (resp.ok) {
      const names = data.data.apps.map((a) => `${a.name}${a.running ? " (aberto)" : ""}`).join(", ");
      showToast(`Autorizados (${data.data.count}): ${names}`);
    } else {
      showToast(data.message || "Falha ao listar apps.");
    }
  }

  function renderApprovals(list) {
    currentApprovals = Array.isArray(list) ? list : [];
    const req = currentApprovals[0];
    if (!req) {
      approvalModal.classList.remove("open");
      approvalModal.setAttribute("aria-hidden", "true");
      return;
    }
    approvalTitle.textContent = req.description || req.action;
    approvalReason.textContent = req.reason || "Esta ação requer sua autorização explícita.";
    approvalMeta.textContent = `Destino: ${req.agent_id} · Ação: ${req.action} · Params: ${JSON.stringify(req.params)}`;
    approvalModal.classList.add("open");
    approvalModal.setAttribute("aria-hidden", "false");
  }

  async function handleMediaClick(btn) {
    const target = activeAgents[0]?.agent_id;
    if (!target) {
      showToast("Nenhum PC Principal conectado.");
      return;
    }
    const action = btn.dataset.media;
    const steps = Number(btn.dataset.steps || 1);
    const res = await postJson(`/api/agents/${encodeURIComponent(target)}/media`, { action, steps });
    if (res.ok) showToast(`Mídia: ${action}`);
    else showToast(res.data.message || "Falha ao controlar mídia.");
  }

  async function handleOpenUrl() {
    const target = activeAgents[0]?.agent_id;
    const url = (quickUrlInput.value || "").trim();
    if (!target) {
      showToast("Nenhum PC Principal conectado.");
      return;
    }
    if (!url) {
      showToast("Digite um endereço (ex: youtube.com).");
      return;
    }
    const background = urlBgToggle ? Boolean(urlBgToggle.checked) : false;
    const res = await postJson(`/api/agents/${encodeURIComponent(target)}/open-url`, { url, background });
    if (res.ok) {
      quickUrlInput.value = "";
      showToast(`Abrindo ${res.data.data.url}${background ? " (2º plano)" : ""}`);
    } else {
      showToast(res.data.message || "Endereço inválido ou bloqueado.");
    }
  }

  document.querySelectorAll(".media-btn[data-media]").forEach((btn) => {
    btn.addEventListener("click", () => handleMediaClick(btn));
  });
  document.querySelectorAll(".shortcut-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const target = activeAgents[0]?.agent_id;
      if (!target) {
        showToast("Nenhum PC Principal conectado.");
        return;
      }
      const name = btn.dataset.shortcut;
      const res = await postJson(`/api/agents/${encodeURIComponent(target)}/shortcut`, { name });
      if (res.ok) showToast(`Atalho executado: ${name}`);
      else showToast(res.data.message || "Falha no atalho.");
    });
  });
  document.querySelectorAll(".discord-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const target = activeAgents[0]?.agent_id;
      if (!target) {
        showToast("Nenhum PC Principal conectado.");
        return;
      }
      const action = btn.dataset.discord;
      const query = btn.dataset.query || "";
      const res = await postJson(`/api/agents/${encodeURIComponent(target)}/command`, {
        action: "discord.control",
        params: { action, query, background: true },
      });
      const payload = res.data?.data || {};
      if (res.ok && payload.ok !== false) {
        showToast(`Discord: ${btn.textContent.replace("DC: ", "")} ok`);
      } else {
        showToast(payload.message || res.data?.message || "Falha no comando do Discord.");
      }
    });
  });

  async function scanDiscoveredApps() {
    const target = activeAgents[0]?.agent_id;
    if (!target || !discoveredAppsListEl) {
      showToast("Nenhum PC Principal conectado.");
      return;
    }
    const q = (appSearchInput?.value || "").trim();
    if (appsSummaryEl) appsSummaryEl.textContent = "Escaneando aplicativos e jogos no PC...";
    try {
      const resp = await fetch(`/api/agents/${encodeURIComponent(target)}/apps/discover?query=${encodeURIComponent(q)}&limit=60`);
      const body = await resp.json();
      if (!resp.ok) {
        if (appsSummaryEl) appsSummaryEl.textContent = body.message || "Falha ao escanear.";
        return;
      }
      const d = body.data || {};
      const apps = d.apps || [];
      const games = d.games || [];
      if (appsSummaryEl) {
        appsSummaryEl.textContent = `${d.count || 0} apps encontrados · ${games.length} jogos Steam · launchers: ${(d.launchers || []).join(", ") || "—"}`;
      }
      discoveredAppsListEl.innerHTML = "";
      if (!apps.length) {
        discoveredAppsListEl.innerHTML = '<li class="event-empty">Nenhum aplicativo encontrado para esse filtro.</li>';
        return;
      }
      for (const app of apps) {
        const li = document.createElement("li");
        li.className = "memory-item";
        const span = document.createElement("span");
        span.textContent = `[${app.source}] ${app.name}`;
        const openBg = document.createElement("button");
        openBg.className = "copy-btn";
        openBg.type = "button";
        openBg.textContent = "2º plano";
        openBg.addEventListener("click", async () => {
          const r = await postJson(`/api/agents/${encodeURIComponent(target)}/apps/open-any`, { name: app.name, background: true });
          showToast(r.ok ? `Abrindo ${app.name} (2º plano)` : (r.data.message || "Erro ao abrir."));
        });
        const openFg = document.createElement("button");
        openFg.className = "copy-btn";
        openFg.type = "button";
        openFg.textContent = "Ver";
        openFg.addEventListener("click", async () => {
          const r = await postJson(`/api/agents/${encodeURIComponent(target)}/apps/open-any`, { name: app.name, background: false });
          showToast(r.ok ? `Abrindo ${app.name}` : (r.data.message || "Erro ao abrir."));
        });
        const wrap = document.createElement("span");
        wrap.style.display = "inline-flex";
        wrap.style.gap = "4px";
        wrap.append(openBg, openFg);
        li.append(span, wrap);
        discoveredAppsListEl.appendChild(li);
      }
    } catch {
      if (appsSummaryEl) appsSummaryEl.textContent = "Erro ao comunicar com o PC Principal.";
    }
  }

  if (btnAppsScan) btnAppsScan.addEventListener("click", scanDiscoveredApps);
  if (appSearchInput) {
    appSearchInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") scanDiscoveredApps();
    });
  }
  btnOpenUrl.addEventListener("click", handleOpenUrl);
  quickUrlInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") handleOpenUrl();
  });

  btnApprove.addEventListener("click", async () => {
    const req = currentApprovals[0];
    if (!req) return;
    const res = await postJson(`/api/approvals/${encodeURIComponent(req.id)}/approve`);
    if (res.ok) showToast("Ação autorizada e concluída!");
    else showToast(res.data.message || "Falha ao executar ação autorizada.");
  });

  btnDeny.addEventListener("click", async () => {
    const req = currentApprovals[0];
    if (!req) return;
    await postJson(`/api/approvals/${encodeURIComponent(req.id)}/deny`);
    showToast("Ação cancelada.");
  });

  const audioVizBars = Array.from(document.querySelectorAll("#audio-viz span"));
  const hudDrawerEl = document.getElementById("hud-drawer");
  const hudWindowBar = document.getElementById("hud-window-bar");
  const btnHudFloat = document.getElementById("btn-hud-float");
  const btnHudClose = document.getElementById("btn-hud-close");

  function updateAudioViz(level) {
    if (!audioVizBars.length) return;
    const mid = (audioVizBars.length - 1) / 2;
    audioVizBars.forEach((bar, i) => {
      const dist = Math.abs(i - mid) / mid;
      const weight = Math.max(0.25, 1 - dist * 0.72);
      const jitter = level > 0.03 ? (0.72 + Math.random() * 0.45) : 1;
      const h = Math.round(4 + level * 14 * weight * jitter);
      bar.style.height = `${Math.min(18, Math.max(4, h))}px`;
    });
  }

  function applyMicTelemetry(msg) {
    const level = Math.max(0, Math.min(1, Number(msg.level || 0)));
    document.documentElement.style.setProperty("--mic-level", level.toFixed(3));
    if (micBarFill) micBarFill.style.width = `${Math.round(level * 100)}%`;
    updateAudioViz(msg.listening ? level : 0);
    if (micDot) micDot.classList.toggle("mic-on", Boolean(msg.listening));
    if (micChipText) {
      if (!msg.listening) micChipText.textContent = "MIC OFF";
      else if (msg.awaiting) micChipText.textContent = "ESCUTANDO";
      else micChipText.textContent = "MIC ATIVO";
    }
    if (liveHearingEl && msg.hearing) {
      liveHearingEl.textContent = `Ouvindo: "${msg.hearing}"`;
      liveHearingEl.classList.add("show");
      clearTimeout(hearingFadeTimer);
      hearingFadeTimer = setTimeout(() => {
        liveHearingEl.classList.remove("show");
      }, 2400);
    }
  }

  function applyVoiceStatus(voice) {
    if (!voice) return;
    voiceListening = Boolean(voice.listening);
    if (micDot) micDot.classList.toggle("mic-on", voiceListening);
    if (micChipText) micChipText.textContent = voiceListening ? "MIC ATIVO" : "MIC OFF";
    if (!voiceListening && micBarFill) micBarFill.style.width = "0%";
    if (btnVoiceToggle) {
      btnVoiceToggle.textContent = voiceListening ? "Pausar Voz" : "Ativar Voz";
    }
    if (voice.config) {
      if (voiceTargetSelect) voiceTargetSelect.value = voice.config.output_target || "notebook";
      if (voiceVolumeInput) voiceVolumeInput.value = String(voice.config.volume ?? 1.0);
      if (voiceSpeedInput) voiceSpeedInput.value = String(voice.config.speed ?? 1.0);
      if (voiceNameSelect && Array.isArray(voice.available_voices) && voice.available_voices.length) {
        voiceNameSelect.innerHTML = "";
        for (const v of voice.available_voices) {
          const opt = document.createElement("option");
          opt.value = v.name;
          opt.textContent = `Voz: ${v.name}`;
          voiceNameSelect.appendChild(opt);
        }
        voiceNameSelect.value = voice.config.voice_name || voice.available_voices[0].name;
      }
    }
  }

  async function saveVoiceConfig(patch) {
    const res = await postJson("/api/voice/config", patch);
    if (res.ok) showToast("Configuração de áudio atualizada.");
  }

  if (btnVoiceToggle) {
    btnVoiceToggle.addEventListener("click", async () => {
      const endpoint = voiceListening ? "/api/voice/stop" : "/api/voice/start";
      const res = await postJson(endpoint);
      if (res.ok) {
        showToast(voiceListening ? "Escuta de voz pausada." : 'Escutando palavra de ativação "JARVIS".');
      } else {
        showToast(res.data.message || "Falha ao alternar escuta de voz.");
      }
    });
  }

  if (btnVoiceTest) {
    btnVoiceTest.addEventListener("click", async () => {
      const res = await postJson("/api/voice/speak", {
        text: "Sistemas operacionais, senhor. Voz local ativada e pronta para uso.",
      });
      if (res.ok) showToast(`Fala reproduzida (${res.data.target}).`);
      else showToast(res.data.message || "Modelo de voz ainda não instalado.");
    });
  }

  if (btnVoiceStop) {
    btnVoiceStop.addEventListener("click", async () => {
      await postJson("/api/voice/stop-speaking");
      showToast("Reprodução interrompida.");
    });
  }

  if (voiceTargetSelect) {
    voiceTargetSelect.addEventListener("change", () => saveVoiceConfig({ output_target: voiceTargetSelect.value }));
  }
  if (voiceVolumeInput) {
    voiceVolumeInput.addEventListener("change", () => saveVoiceConfig({ volume: Number(voiceVolumeInput.value) }));
  }
  if (voiceSpeedInput) {
    voiceSpeedInput.addEventListener("change", () => saveVoiceConfig({ speed: Number(voiceSpeedInput.value) }));
  }

  function appendChat(role, text) {
    if (!chatHistoryEl || !text) return;
    const div = document.createElement("div");
    div.className = `chat-msg ${role}`;
    div.textContent = role === "user" ? `Você: ${text}` : `JARVIS: ${text}`;
    chatHistoryEl.appendChild(div);
    while (chatHistoryEl.children.length > 10) {
      chatHistoryEl.removeChild(chatHistoryEl.firstChild);
    }
    chatHistoryEl.scrollTop = chatHistoryEl.scrollHeight;
  }

  async function handleBrainSend() {
    const message = (brainInput.value || "").trim();
    if (!message) return;
    brainInput.value = "";
    appendChat("user", message);
    const res = await postJson("/api/brain/chat", { message, speak: false });
    if (res.ok) {
      appendChat("assistant", res.data.reply || "Concluído.");
      showToast(res.data.reply ? res.data.reply.slice(0, 72) : "Concluído.");
    } else {
      appendChat("assistant", "Não foi possível processar a mensagem.");
    }
  }

  async function loadAudioDevices() {
    try {
      const resp = await fetch("/api/voice/devices");
      if (!resp.ok) return;
      const data = await resp.json();
      if (voiceInputSelect && Array.isArray(data.notebook?.inputs)) {
        const current = voiceInputSelect.value;
        voiceInputSelect.innerHTML = '<option value="">Mic: Padrão</option>';
        for (const dev of data.notebook.inputs) {
          const opt = document.createElement("option");
          opt.value = String(dev.id);
          opt.textContent = `Mic: ${dev.name.slice(0, 26)}`;
          voiceInputSelect.appendChild(opt);
        }
        if (current) voiceInputSelect.value = current;
      }
      if (voicePcOutputSelect && Array.isArray(data.pc_outputs)) {
        const current = voicePcOutputSelect.value;
        voicePcOutputSelect.innerHTML = '<option value="">PC: Padrão</option>';
        for (const dev of data.pc_outputs) {
          const opt = document.createElement("option");
          opt.value = dev.id == null ? "" : String(dev.id);
          opt.textContent = `PC: ${String(dev.name).slice(0, 26)}`;
          voicePcOutputSelect.appendChild(opt);
        }
        if (current) voicePcOutputSelect.value = current;
      }
    } catch {
      // mantém opções padrão
    }
  }

  async function loadMemories() {
    if (!memoryListEl) return;
    try {
      const [itemsResp, statsResp, remResp] = await Promise.all([
        fetch("/api/memory/items?limit=25"),
        fetch("/api/memory/stats"),
        fetch("/api/memory/reminders?status=pending&limit=20"),
      ]);
      const itemsData = await itemsResp.json();
      const statsData = await statsResp.json();
      const remData = await remResp.json();
      if (memoryStatsLabel) {
        const engineTag = statsData.fts5_enabled ? "FTS5+WAL" : "WAL";
        memoryStatsLabel.textContent = `${statsData.memories_count || 0} memórias · ${statsData.reminders_pending || 0} lembretes · ${statsData.db_size_kb || 0} KB (${engineTag})`;
      }
      memoryListEl.innerHTML = "";
      const items = itemsData.items || [];
      if (!items.length) {
        memoryListEl.innerHTML = '<li class="event-empty">Nenhuma memória importante salva ainda.</li>';
      } else {
        for (const m of items) {
          const li = document.createElement("li");
          li.className = "memory-item";
          const span = document.createElement("span");
          span.textContent = `[${m.category}] ${m.value}`;
          const del = document.createElement("button");
          del.className = "memory-del-btn";
          del.type = "button";
          del.textContent = "Apagar";
          del.addEventListener("click", async () => {
            await fetch(`/api/memory/items/${m.id}`, { method: "DELETE" });
            loadMemories();
          });
          li.append(span, del);
          memoryListEl.appendChild(li);
        }
      }
      if (remindersListEl) {
        remindersListEl.innerHTML = "";
        const rems = remData.items || [];
        if (!rems.length) {
          remindersListEl.innerHTML = '<li class="event-empty">Nenhum lembrete pendente.</li>';
        } else {
          for (const r of rems) {
            const li = document.createElement("li");
            li.className = "memory-item";
            const span = document.createElement("span");
            span.textContent = `${r.text} · ${formatEventTime(r.due_at_iso)}`;
            const del = document.createElement("button");
            del.className = "memory-del-btn";
            del.type = "button";
            del.textContent = "Concluir";
            del.addEventListener("click", async () => {
              await fetch(`/api/memory/reminders/${r.id}`, { method: "DELETE" });
              loadMemories();
            });
            li.append(span, del);
            remindersListEl.appendChild(li);
          }
        }
      }
    } catch {
      memoryListEl.innerHTML = '<li class="event-empty">Erro ao carregar memórias.</li>';
    }
  }

  async function loadHostHealth() {
    try {
      const resp = await fetch("/api/host/health");
      if (!resp.ok) return;
      const data = await resp.json();
      const r = data.resources || {};
      if (healthHostRamEl) healthHostRamEl.textContent = `${r.host_ram_used_gb ?? "?"}/${r.host_ram_total_gb ?? "?"} GB (${r.host_ram_percent ?? "?"}%)`;
      if (healthHostCpuEl) healthHostCpuEl.textContent = `${r.host_cpu_percent ?? "?"}%`;
      if (healthJarvisRamEl) healthJarvisRamEl.textContent = `${r.jarvis_process_ram_mb ?? "?"} MB`;
      if (healthExtraEl) {
        const memTag = data.memory?.fts5_enabled ? "FTS5+WAL" : "WAL";
        healthExtraEl.textContent = `LLM: ${data.brain_loaded ? "carregado" : "ocioso (RAM livre)"} · Voz: ${data.voice_listening ? "escutando" : "pausada"} · SQLite ${memTag}: ${data.memory?.db_size_kb ?? 0} KB · Lembretes: ${data.memory?.reminders_pending ?? 0}`;
      }
    } catch {
      // ignora erro temporário
    }
  }

  document.querySelectorAll(".hud-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      const name = tab.dataset.tab;
      document.querySelectorAll(".hud-tab").forEach((t) => t.classList.toggle("active", t === tab));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.dataset.panel === name));
      if (name === "memory") loadMemories();
      if (name === "health") loadHostHealth();
      if (name === "pcapps") scanDiscoveredApps();
    });
  });

  if (voiceInputSelect) {
    voiceInputSelect.addEventListener("change", () => {
      const val = voiceInputSelect.value === "" ? null : Number(voiceInputSelect.value);
      saveVoiceConfig({ input_device_id: val });
    });
  }
  if (voicePcOutputSelect) {
    voicePcOutputSelect.addEventListener("change", () => {
      const val = voicePcOutputSelect.value === "" ? null : Number(voicePcOutputSelect.value);
      saveVoiceConfig({ pc_output_device_id: val });
    });
  }
  if (voiceNameSelect) {
    voiceNameSelect.addEventListener("change", () => saveVoiceConfig({ voice_name: voiceNameSelect.value }));
  }
  if (btnMemoryRefresh) btnMemoryRefresh.addEventListener("click", loadMemories);
  if (btnMemoryPrune) {
    btnMemoryPrune.addEventListener("click", async () => {
      await postJson("/api/memory/prune");
      showToast("Poda de histórico executada.");
      loadMemories();
    });
  }
  if (btnHealthRefresh) btnHealthRefresh.addEventListener("click", loadHostHealth);
  if (btnOptimizeRam) {
    btnOptimizeRam.addEventListener("click", async () => {
      const res = await postJson("/api/host/optimize-memory");
      if (res.ok) {
        showToast("RAM otimizada e modelos ociosos liberados.");
        loadHostHealth();
      }
    });
  }

  if (btnBrainSend) btnBrainSend.addEventListener("click", handleBrainSend);
  if (brainInput) {
    brainInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") handleBrainSend();
    });
  }

  if (btnEmergency) {
    btnEmergency.addEventListener("click", async () => {
      const res = await postJson("/api/emergency-stop");
      if (res.ok) showToast("Interrupção de emergência acionada.");
    });
  }

  btnSelfTest.addEventListener("click", runSelfTest);
  btnPing.addEventListener("click", runPing);
  btnSysInfo.addEventListener("click", runSystemInfo);
  btnApps.addEventListener("click", runListApps);
  btnInfo.addEventListener("click", runAgentInfo);
  btnCopyUrl.addEventListener("click", () => copyText(currentLanUrl, "Endereço LAN"));
  btnCopyToken.addEventListener("click", async () => {
    const res = await postJson("/api/connection-info/token");
    if (res.ok && res.data.token) {
      await copyText(res.data.token, "Token");
    } else {
      showToast("Não foi possível ler o token local.");
    }
  });

  if (micChip) {
    micChip.addEventListener("click", async () => {
      const endpoint = voiceListening ? "/api/voice/stop" : "/api/voice/start";
      const res = await postJson(endpoint);
      if (res.ok) {
        showToast(voiceListening ? "Microfone pausado." : 'Microfone ativo — diga "JARVIS".');
      } else {
        showToast(res.data.message || "Falha ao alternar microfone.");
      }
    });
  }

  hudToggle.addEventListener("click", toggleHud);
  pcChip.addEventListener("click", () => setHudOpen(true));
  coreButton.addEventListener("click", toggleHud);
  coreButton.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      toggleHud();
    }
  });

  window.addEventListener("keydown", (e) => {
    if (
      document.activeElement === quickUrlInput ||
      document.activeElement === brainInput ||
      document.activeElement === appSearchInput
    ) return;
    if (e.key === "h" || e.key === "H") toggleHud();
    if (e.key === "Escape") setHudOpen(false);
  });

  function connectUIWebSocket() {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${proto}//${location.host}/ws/ui`;
    socket = new WebSocket(wsUrl);

    socket.onopen = () => {
      wsLinkPill.textContent = "LINK ATIVO";
      wsLinkPill.className = "pill pill-cyan";
      loadAudioDevices();
    };

    socket.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "snapshot") applySnapshot(msg.snapshot);
        else if (msg.type === "state") applyState(msg.state);
        else if (msg.type === "agents") renderAgents(msg.agents);
        else if (msg.type === "approvals") renderApprovals(msg.approvals);
        else if (msg.type === "voice") applyVoiceStatus(msg.voice);
        else if (msg.type === "mic") applyMicTelemetry(msg);
        else if (msg.type === "event") {
          if (msg.agents) renderAgents(msg.agents);
          if (msg.event) renderEvents([...recentEvents, msg.event]);
        }
      } catch {
        // ignora payload malformado
      }
    };

    socket.onclose = () => {
      wsLinkPill.textContent = "RECONECTANDO";
      wsLinkPill.className = "pill pill-offline";
      applyState({
        status: "offline",
        activity: "Host desconectado",
        detail: "Tentando restabelecer conexão com o servidor local...",
      });
      setTimeout(connectUIWebSocket, 1800);
    };
  }

  // Poeira holográfica ultraleve em canvas (pausa automaticamente quando janela fica oculta)
  const canvas = document.getElementById("bg-canvas");
  const ctx = canvas.getContext("2d");
  let particles = [];
  let rafId = null;

  function resizeCanvas() {
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
    particles = Array.from({ length: 34 }, () => ({
      x: Math.random() * canvas.width,
      y: Math.random() * canvas.height,
      r: 0.6 + Math.random() * 1.4,
      vx: (Math.random() - 0.5) * 0.14,
      vy: (Math.random() - 0.5) * 0.14,
      a: 0.12 + Math.random() * 0.34,
    }));
  }

  function drawFrame() {
    if (document.hidden) {
      rafId = requestAnimationFrame(drawFrame);
      return;
    }
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    for (const p of particles) {
      p.x += p.vx;
      p.y += p.vy;
      if (p.x < 0) p.x = canvas.width;
      if (p.x > canvas.width) p.x = 0;
      if (p.y < 0) p.y = canvas.height;
      if (p.y > canvas.height) p.y = 0;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(0, 212, 255, ${p.a})`;
      ctx.fill();
    }
    rafId = requestAnimationFrame(drawFrame);
  }

  window.addEventListener("resize", resizeCanvas);
  resizeCanvas();
  rafId = requestAnimationFrame(drawFrame);

  function applyTheme(theme) {
    const allowed = new Set(["cyan", "gold", "emerald", "crimson"]);
    const safe = allowed.has(theme) ? theme : "cyan";
    body.dataset.theme = safe;
    document.querySelectorAll(".theme-dot").forEach((dot) => {
      dot.classList.toggle("active", dot.dataset.theme === safe);
    });
    try { localStorage.setItem("jarvis_theme", safe); } catch {}
  }
  let savedTheme = "cyan";
  try { savedTheme = localStorage.getItem("jarvis_theme") || "cyan"; } catch {}
  applyTheme(savedTheme);
  document.querySelectorAll(".theme-dot").forEach((dot) => {
    dot.addEventListener("click", () => applyTheme(dot.dataset.theme));
  });

  // Janela flutuante arrastável
  if (btnHudClose) {
    btnHudClose.addEventListener("click", () => setHudOpen(false));
  }
  if (btnHudFloat && hudDrawerEl) {
    btnHudFloat.addEventListener("click", () => {
      const isFloating = hudDrawerEl.classList.toggle("floating");
      body.classList.toggle("hud-floating", isFloating);
      btnHudFloat.textContent = isFloating ? "FIXAR" : "FLUTUAR";
      if (!isFloating) {
        hudDrawerEl.style.left = "";
        hudDrawerEl.style.top = "";
        hudDrawerEl.style.transform = "";
      }
    });
  }
  if (hudWindowBar && hudDrawerEl) {
    let dragging = false;
    let offsetX = 0;
    let offsetY = 0;
    hudWindowBar.addEventListener("mousedown", (e) => {
      if (!hudDrawerEl.classList.contains("floating")) return;
      if (e.target.closest("button")) return;
      const rect = hudDrawerEl.getBoundingClientRect();
      dragging = true;
      offsetX = e.clientX - rect.left;
      offsetY = e.clientY - rect.top;
      hudDrawerEl.style.transform = "none";
      hudDrawerEl.style.left = `${rect.left}px`;
      hudDrawerEl.style.top = `${rect.top}px`;
    });
    window.addEventListener("mousemove", (e) => {
      if (!dragging) return;
      const x = Math.max(8, Math.min(window.innerWidth - 180, e.clientX - offsetX));
      const y = Math.max(8, Math.min(window.innerHeight - 80, e.clientY - offsetY));
      hudDrawerEl.style.left = `${x}px`;
      hudDrawerEl.style.top = `${y}px`;
    });
    window.addEventListener("mouseup", () => { dragging = false; });
  }

  // Monitoramento em tempo real (a cada 4s enquanto o painel estiver aberto)
  setInterval(() => {
    if (body.classList.contains("hud-open")) {
      loadHostHealth();
    }
  }, 4000);

  connectUIWebSocket();
})();
