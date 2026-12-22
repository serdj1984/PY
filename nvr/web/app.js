const state = {
  user: null,
  cameras: [],
  currentCamera: null,
  view: "cameras",
  hls: null,
  mode: "live",
  archive: { segments: [], events: [] },
  timelineView: null,
};

const $ = (id) => document.getElementById(id);

async function api(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && path !== "/api/login") {
    showLogin();
    throw new Error(data.detail || "Нужно войти");
  }
  if (!response.ok) {
    throw new Error(data.detail || "Ошибка запроса");
  }
  return data;
}

function showLogin() {
  $("login-screen").classList.remove("hidden");
  $("app").classList.add("hidden");
}

function showApp() {
  $("login-screen").classList.add("hidden");
  $("app").classList.remove("hidden");
}

function setView(view) {
  state.view = view;
  document.querySelectorAll(".nav button").forEach((button) => {
    button.classList.toggle("active", button.dataset.view === view);
  });
  $("view-cameras").classList.toggle("hidden", view !== "cameras");
  $("view-events").classList.toggle("hidden", view !== "events");
  $("view-settings").classList.toggle("hidden", view !== "settings");
  if (view === "events") loadEvents();
  if (view === "settings") loadSettings();
}

function formatTime(value) {
  if (!value) return "";
  return new Date(value).toLocaleString("ru-RU");
}

function statusLabel(status) {
  return {
    new: "Новое",
    suspicious: "Подозрительное",
    alarm: "Тревожное",
    processing: "В обработке",
    false: "Ложная тревога",
  }[status] || status;
}

function typeLabel(type) {
  return {
    motion: "Движение",
    online: "Камера в сети",
    offline: "Нет сигнала",
  }[type] || type;
}

async function boot() {
  try {
    const me = await api("/api/me");
    state.user = me;
    $("user-name").textContent = me.username;
    $("server-name").textContent = me.server_name;
    showApp();
    await refreshCameras();
    await refreshStatusBadge();
    setInterval(refreshCameras, 8000);
    setInterval(refreshStatusBadge, 10000);
  } catch (_error) {
    showLogin();
  }
}

async function refreshStatusBadge() {
  try {
    const status = await api("/api/status");
    $("server-name").textContent = status.server_name;
    const badge = $("event-badge");
    badge.textContent = String(status.new_events);
    badge.classList.toggle("hidden", !status.new_events);
    if (state.view === "settings") {
      $("status-card").innerHTML = `
        <p>Камер: <strong>${status.cameras}</strong></p>
        <p>Новых событий: <strong>${status.new_events}</strong></p>
        <p>Архив: <strong>${(status.archive_bytes / 1024 / 1024).toFixed(1)} МБ</strong></p>
        <p>Свободно на диске: <strong>${(status.disk_free_bytes / 1024 / 1024 / 1024).toFixed(1)} ГБ</strong></p>
      `;
    }
  } catch (_error) {
    /* сессия могла закончиться */
  }
}

async function refreshCameras() {
  state.cameras = await api("/api/cameras");
  renderCameraList();
  if (!state.currentCamera) renderMosaic();
  else {
    const fresh = state.cameras.find((camera) => camera.id === state.currentCamera.id);
    if (fresh) {
      state.currentCamera = fresh;
      if (state.mode !== "archive") {
        $("player-status").textContent = fresh.online ? "в сети" : "нет сигнала";
      }
    }
  }
}

function renderCameraList() {
  const list = $("camera-list");
  list.innerHTML = state.cameras.map((camera) => `
    <button class="camera-item ${state.currentCamera && state.currentCamera.id === camera.id ? "active" : ""}" data-id="${camera.id}">
      <span>${camera.name}</span>
      <span class="dot ${camera.online ? "on" : ""}"></span>
    </button>
  `).join("");
  list.querySelectorAll(".camera-item").forEach((button) => {
    button.addEventListener("click", () => openCamera(Number(button.dataset.id)));
  });
}

function renderMosaic() {
  $("player-panel").classList.add("hidden");
  $("mosaic").classList.remove("hidden");
  $("mosaic").innerHTML = state.cameras.map((camera) => `
    <article class="tile" data-id="${camera.id}">
      <img alt="${camera.name}" src="/api/cameras/${camera.id}/snapshot.jpg?t=${Date.now()}" onerror="this.replaceWith(Object.assign(document.createElement('div'), {className:'placeholder', textContent:'Нет кадра'}))">
      <div class="tile-body">
        <strong>${camera.name}</strong>
        <span class="dot ${camera.online ? "on" : ""}"></span>
      </div>
    </article>
  `).join("") || `<p class="muted">Камер пока нет. Добавьте первую камеру слева.</p>`;
  $("mosaic").querySelectorAll(".tile").forEach((tile) => {
    tile.addEventListener("click", () => openCamera(Number(tile.dataset.id)));
  });
}

function stopPlayer() {
  if (state.hls) {
    state.hls.destroy();
    state.hls = null;
  }
  $("player").removeAttribute("src");
  $("player").load();
}

async function openCamera(cameraId) {
  const camera = state.cameras.find((item) => item.id === cameraId);
  if (!camera) return;
  state.currentCamera = camera;
  setView("cameras");
  $("mosaic").classList.add("hidden");
  $("player-panel").classList.remove("hidden");
  $("player-title").textContent = camera.name;
  $("player-status").textContent = camera.online ? "в сети" : "нет сигнала";
  const now = new Date();
  const localDate = new Date(now.getTime() - now.getTimezoneOffset() * 60000);
  $("archive-date").value = localDate.toISOString().slice(0, 10);
  renderCameraList();
  await startLive();
  await loadTimeline();
  await loadCameraEvents();
}

async function startLive() {
  state.mode = "live";
  if (state.currentCamera) {
    $("player-status").textContent = state.currentCamera.online ? "в сети" : "нет сигнала";
  }
  stopPlayer();
  const video = $("player");
  const src = `/api/cameras/${state.currentCamera.id}/live/index.m3u8`;
  if (window.Hls && Hls.isSupported()) {
    state.hls = new Hls({ liveDurationInfinity: true });
    state.hls.loadSource(src);
    state.hls.attachMedia(video);
    state.hls.on(Hls.Events.MANIFEST_PARSED, () => video.play().catch(() => {}));
  } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
    video.src = src;
    video.play().catch(() => {});
  }
}

function dayBounds(dateValue) {
  const start = new Date(`${dateValue}T00:00:00`).getTime();
  return { start, end: start + 24 * 3600 * 1000 };
}

function segmentEnd(segment) {
  const from = new Date(segment.started_at).getTime();
  return segment.ended_at ? new Date(segment.ended_at).getTime() : from + 30000;
}

function fitTimelineView(dateValue, segments) {
  const day = dayBounds(dateValue);
  if (!segments.length) {
    state.timelineView = { start: day.start, end: day.end };
    return;
  }
  const first = new Date(segments[0].started_at).getTime();
  const last = segmentEnd(segments[segments.length - 1]);
  const pad = Math.max(5 * 60 * 1000, (last - first) * 0.15);
  state.timelineView = {
    start: Math.max(day.start, first - pad),
    end: Math.min(day.end, last + pad),
  };
}

function renderTimeline() {
  const dateValue = $("archive-date").value;
  const day = dayBounds(dateValue);
  const view = state.timelineView || day;
  const span = Math.max(1000, view.end - view.start);
  const timeline = $("timeline");
  timeline.innerHTML = "";

  const tickCount = 4;
  for (let i = 0; i <= tickCount; i += 1) {
    const at = view.start + (span * i) / tickCount;
    const tick = document.createElement("div");
    tick.className = "tick";
    tick.style.left = `${(i / tickCount) * 100}%`;
    tick.textContent = new Date(at).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
    timeline.appendChild(tick);
  }

  state.archive.segments.forEach((segment) => {
    const from = new Date(segment.started_at).getTime();
    const to = segmentEnd(segment);
    if (to < view.start || from > view.end) return;
    const left = ((Math.max(from, view.start) - view.start) / span) * 100;
    const right = ((Math.min(to, view.end) - view.start) / span) * 100;
    const bar = document.createElement("div");
    bar.className = "seg";
    bar.style.left = `${left}%`;
    bar.style.width = `${Math.max(1.2, right - left)}%`;
    bar.title = formatTime(segment.started_at);
    bar.addEventListener("click", (event) => {
      event.stopPropagation();
      playSegment(segment);
    });
    timeline.appendChild(bar);
  });

  state.archive.events.filter((event) => event.type === "motion").forEach((event) => {
    const at = new Date(event.started_at).getTime();
    if (at < view.start || at > view.end) return;
    const mark = document.createElement("div");
    mark.className = "mark";
    mark.style.left = `${((at - view.start) / span) * 100}%`;
    timeline.appendChild(mark);
  });

  $("timeline-label").textContent = `Архив: ${new Date(view.start).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" })} — ${new Date(view.end).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" })}`;
  $("segment-list").innerHTML = state.archive.segments.map((segment) => `
    <button type="button" data-segment="${segment.id}">${new Date(segment.started_at).toLocaleTimeString("ru-RU")}</button>
  `).join("") || `<span class="muted">За этот день записей пока нет.</span>`;
  $("segment-list").querySelectorAll("button").forEach((button) => {
    button.addEventListener("click", () => {
      const segment = state.archive.segments.find((item) => item.id === Number(button.dataset.segment));
      if (segment) playSegment(segment);
    });
  });
}

function zoomTimeline(factor) {
  const dateValue = $("archive-date").value;
  const day = dayBounds(dateValue);
  const view = state.timelineView || day;
  const center = (view.start + view.end) / 2;
  const half = ((view.end - view.start) * factor) / 2;
  const minSpan = 2 * 60 * 1000;
  const nextHalf = Math.max(minSpan / 2, half);
  state.timelineView = {
    start: Math.max(day.start, center - nextHalf),
    end: Math.min(day.end, center + nextHalf),
  };
  renderTimeline();
}

async function loadTimeline() {
  if (!state.currentCamera) return;
  const dateValue = $("archive-date").value;
  state.archive = await api(`/api/archive?camera_id=${state.currentCamera.id}&date=${dateValue}`);
  fitTimelineView(dateValue, state.archive.segments);
  renderTimeline();
}

function playSegment(segment) {
  state.mode = "archive";
  $("player-status").textContent = "архив";
  stopPlayer();
  const video = $("player");
  video.src = `/api/segments/${segment.id}/video.mp4`;
  video.play().catch(() => {});
}

async function loadCameraEvents() {
  if (!state.currentCamera) return;
  const events = await api(`/api/events?camera_id=${state.currentCamera.id}&limit=8`);
  $("camera-events").innerHTML = events.map(renderEventCard).join("") || `<p class="muted">Событий по камере пока нет.</p>`;
  bindEventCards($("camera-events"));
}

function renderEventCard(event) {
  const image = event.has_snapshot
    ? `<img alt="" src="/api/events/${event.id}/snapshot.jpg">`
    : `<div class="placeholder">Нет кадра</div>`;
  return `
    <article class="event-card" data-id="${event.id}">
      ${image}
      <div>
        <strong>${typeLabel(event.type)}</strong>
        <div class="muted">${event.camera_name || ""} · ${formatTime(event.started_at)}</div>
        <div>${statusLabel(event.status)}</div>
        <p>${event.comment || event.details || ""}</p>
        <div class="player-actions">
          <select data-status="${event.id}">
            ${["new", "suspicious", "alarm", "processing", "false"].map((status) => `
              <option value="${status}" ${event.status === status ? "selected" : ""}>${statusLabel(status)}</option>
            `).join("")}
          </select>
        </div>
      </div>
    </article>
  `;
}

function bindEventCards(root) {
  root.querySelectorAll("select[data-status]").forEach((select) => {
    select.addEventListener("change", async () => {
      await api(`/api/events/${select.dataset.status}`, {
        method: "PATCH",
        body: JSON.stringify({ status: select.value }),
      });
      if (state.view === "events") await loadEvents();
      else await loadCameraEvents();
      refreshStatusBadge();
    });
  });
}

async function loadEvents() {
  const params = new URLSearchParams();
  if ($("event-filter-type").value) params.set("event_type", $("event-filter-type").value);
  if ($("event-filter-status").value) params.set("status", $("event-filter-status").value);
  const events = await api(`/api/events?${params.toString()}`);
  $("events-list").innerHTML = events.map(renderEventCard).join("") || `<p class="muted">Событий нет.</p>`;
  bindEventCards($("events-list"));
}

async function loadSettings() {
  const settings = await api("/api/settings");
  const form = $("settings-form");
  form.server_name.value = settings.server_name;
  form.retention_days.value = settings.retention_days;
  form.max_disk_gb.value = settings.max_disk_gb;
  refreshStatusBadge();
}

function openCameraDialog(camera) {
  const form = $("camera-form");
  form.reset();
  $("camera-error").classList.add("hidden");
  $("camera-dialog-title").textContent = camera ? "Настройка камеры" : "Новая камера";
  $("delete-camera-btn").classList.toggle("hidden", !camera);
  form.id.value = camera ? camera.id : "";
  form.name.value = camera ? camera.name : "";
  form.url.value = camera ? camera.url : "demo://test";
  form.record_mode.value = camera ? camera.record_mode : "continuous";
  form.motion_sensitivity.value = camera ? camera.motion_sensitivity : 6;
  $("sens-value").textContent = form.motion_sensitivity.value;
  form.motion_enabled.checked = camera ? camera.motion_enabled : true;
  form.enabled.checked = camera ? camera.enabled : true;
  $("camera-dialog").showModal();
}

$("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  $("login-error").classList.add("hidden");
  try {
    await api("/api/login", {
      method: "POST",
      body: JSON.stringify({
        username: form.username.value,
        password: form.password.value,
      }),
    });
    form.password.value = "";
    await boot();
  } catch (error) {
    $("login-error").textContent = error.message;
    $("login-error").classList.remove("hidden");
  }
});

$("logout-btn").addEventListener("click", async () => {
  await api("/api/logout", { method: "POST" });
  stopPlayer();
  showLogin();
});

document.querySelectorAll(".nav button").forEach((button) => {
  button.addEventListener("click", () => {
    if (button.dataset.view === "cameras") {
      state.currentCamera = null;
      stopPlayer();
      renderMosaic();
    }
    setView(button.dataset.view);
  });
});

$("add-camera-btn").addEventListener("click", () => openCameraDialog(null));
$("back-to-mosaic").addEventListener("click", () => {
  state.currentCamera = null;
  stopPlayer();
  renderMosaic();
  renderCameraList();
});
$("live-btn").addEventListener("click", () => startLive());
$("edit-camera-btn").addEventListener("click", () => {
  if (state.currentCamera) openCameraDialog(state.currentCamera);
});
$("archive-date").addEventListener("change", () => loadTimeline());
$("zoom-in").addEventListener("click", () => zoomTimeline(0.5));
$("zoom-out").addEventListener("click", () => zoomTimeline(2));
$("event-filter-type").addEventListener("change", loadEvents);
$("event-filter-status").addEventListener("change", loadEvents);
$("cancel-camera-btn").addEventListener("click", () => $("camera-dialog").close());
$("camera-form").motion_sensitivity.addEventListener("input", (event) => {
  $("sens-value").textContent = event.target.value;
});

$("camera-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const payload = {
    name: form.name.value,
    url: form.url.value,
    record_mode: form.record_mode.value,
    motion_sensitivity: Number(form.motion_sensitivity.value),
    motion_enabled: form.motion_enabled.checked,
    enabled: form.enabled.checked,
  };
  try {
    if (form.id.value) {
      await api(`/api/cameras/${form.id.value}`, { method: "PATCH", body: JSON.stringify(payload) });
    } else {
      await api("/api/cameras", { method: "POST", body: JSON.stringify(payload) });
    }
    $("camera-dialog").close();
    await refreshCameras();
  } catch (error) {
    $("camera-error").textContent = error.message;
    $("camera-error").classList.remove("hidden");
  }
});

$("delete-camera-btn").addEventListener("click", async () => {
  const id = $("camera-form").id.value;
  if (!id || !confirm("Удалить камеру из списка? Архив на диске останется.")) return;
  await api(`/api/cameras/${id}`, { method: "DELETE" });
  $("camera-dialog").close();
  state.currentCamera = null;
  await refreshCameras();
  renderMosaic();
});

document.querySelectorAll(".camera-item").forEach(() => {});
$("camera-list").addEventListener("dblclick", (event) => {
  const button = event.target.closest(".camera-item");
  if (!button) return;
  const camera = state.cameras.find((item) => item.id === Number(button.dataset.id));
  if (camera) openCameraDialog(camera);
});

$("settings-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  await api("/api/settings", {
    method: "PUT",
    body: JSON.stringify({
      server_name: form.server_name.value,
      retention_days: Number(form.retention_days.value),
      max_disk_gb: Number(form.max_disk_gb.value),
    }),
  });
  await boot();
});

$("password-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  await api("/api/password", {
    method: "POST",
    body: JSON.stringify({
      current_password: form.current_password.value,
      new_password: form.new_password.value,
    }),
  });
  showLogin();
});

boot();
