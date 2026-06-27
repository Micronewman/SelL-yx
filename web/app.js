const $ = (selector) => document.querySelector(selector);

const state = {
  positions: Array(17).fill(0),
  displayPositions: Array(17).fill(0),
  target: Array(17).fill(0),
  joints: [],
  actions: [],
  selectedAction: null,
  selectedFrame: 0,
  eventSeq: 0,
  recording: false,
  voiceSession: "",
  audio: null,
  lastVoiceAt: 0,
  activeAction: "",
  ripples: [],
  lastDrawTime: 0,
  statusInitialized: false,
};

const viewers = {
  life: null,
  studio: null,
};

const HOME_POSITIONS = [58, 80, 160, 64, -30, 0, 0, 0, 0, 0, 0, 0, 0, -20, 0, 0, 0];
const LOCKED_JOINTS = new Map([
  [4, -30],
  [13, -20],
]);

const els = {
  lifeCanvas: $("#lifeCanvas"),
  studioCanvas: $("#studioCanvas"),
  micButton: $("#micButton"),
  deviceMode: $("#deviceMode"),
  voiceState: $("#voiceState"),
  actionGrid: $("#actionGrid"),
  frameList: $("#frameList"),
  jointEditor: $("#jointEditor"),
  actionNameInput: $("#actionNameInput"),
  apiKeyInput: $("#apiKeyInput"),
  aiPrompt: $("#aiPrompt"),
};

async function api(path, body = null) {
  const options = body
    ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
    : { method: "GET" };
  const response = await fetch(path, options);
  const data = await response.json();
  if (!data.ok) throw new Error(data.message || "request failed");
  return data;
}

async function boot() {
  bindUi();
  await refreshStatus();
  await refreshActions();
  await setupUrdfViewers();
  setInterval(refreshStatus, 1500);
  setInterval(pollEvents, 80);
  requestAnimationFrame(drawLoop);
}

function bindUi() {
  document.querySelectorAll(".tab-button").forEach((button) => {
    button.addEventListener("click", () => switchPage(button.dataset.page));
  });
  els.micButton.addEventListener("click", toggleRecording);
  document.addEventListener("keydown", (event) => {
    if (event.code === "Space" && !["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) {
      event.preventDefault();
      toggleRecording();
    }
  });
  $("#saveKeyButton").addEventListener("click", saveApiKey);
  $("#draftButton").addEventListener("click", createDraft);
  $("#stopButton").addEventListener("click", () => api("/api/stop", {}));
  $("#addFrameButton").addEventListener("click", addFrame);
  $("#deleteFrameButton").addEventListener("click", deleteFrame);
  $("#previewFrameButton").addEventListener("click", previewFrame);
  $("#saveActionButton").addEventListener("click", saveAction);
}

function switchPage(page) {
  document.querySelectorAll(".tab-button").forEach((button) => {
    button.classList.toggle("is-active", button.dataset.page === page);
  });
  $("#lifePage").classList.toggle("is-active", page === "life");
  $("#studioPage").classList.toggle("is-active", page === "studio");
}

async function refreshStatus() {
  try {
    const data = await api("/api/status");
    setMotionTarget(data.status.positions, state.statusInitialized);
    state.statusInitialized = true;
    state.target = data.status.target;
    state.joints = data.status.joints;
    const forcedHardware = String(data.settings.driver || "").toLowerCase() === "hardware";
    if (data.status.mode === "hardware") {
      els.deviceMode.textContent = "O20 hardware";
    } else if (forcedHardware && data.status.hardware_error) {
      els.deviceMode.textContent = `hardware missing`;
      els.voiceState.textContent = data.status.hardware_error.slice(0, 34);
    } else {
      els.deviceMode.textContent = "smooth sim";
    }
    if (data.settings.qwen.has_api_key) {
      els.apiKeyInput.placeholder = `已保存 ${data.settings.qwen.api_key}，输入新 Key 可覆盖`;
      $("#saveKeyButton").textContent = "Update";
    } else {
      els.apiKeyInput.placeholder = "sk-...";
      $("#saveKeyButton").textContent = "Save";
    }
  } catch (error) {
    els.deviceMode.textContent = "offline";
  }
}

async function refreshActions() {
  const data = await api("/api/actions");
  state.actions = data.actions;
  if (!state.selectedAction && state.actions.length) {
    loadAction(state.actions[0]);
  }
  renderActions();
}

async function setupUrdfViewers() {
  if (!window.O20UrdfViewer) {
    els.voiceState.textContent = "urdf viewer missing";
    return;
  }
  try {
    viewers.life = new O20UrdfViewer(els.lifeCanvas, {
      autoRotate: true,
      yaw: -0.82,
      pitch: 0.42,
      distance: 0.42,
    });
    viewers.studio = new O20UrdfViewer(els.studioCanvas, {
      autoRotate: false,
      yaw: -0.72,
      pitch: 0.48,
      distance: 0.3,
    });
    await Promise.all([viewers.life.load(), viewers.studio.load()]);
    els.voiceState.textContent = "urdf ready";
  } catch (error) {
    els.voiceState.textContent = `urdf failed`;
    console.error(error);
  }
}

async function pollEvents() {
  try {
    const data = await api(`/api/events?after=${state.eventSeq}`);
    for (const event of data.events) {
      state.eventSeq = Math.max(state.eventSeq, event.seq);
      handleEvent(event);
    }
  } catch {
    return;
  }
}

function handleEvent(event) {
  const payload = event.payload || {};
  if (event.kind === "state" && payload.positions) {
    setMotionTarget(payload.positions, true);
    if (state.activeAction) addRipple();
  }
  if (event.kind === "action.started") {
    state.activeAction = payload.title || payload.name || "";
    addRipple();
  }
  if (event.kind === "action.finished" || event.kind === "action.stopped") {
    state.activeAction = "";
  }
  if (event.kind.startsWith("voice.")) {
    const label = event.kind.replace("voice.", "");
    els.voiceState.textContent = label;
    if (event.kind === "voice.text_done" && payload.text) {
      els.voiceState.textContent = payload.text.slice(0, 26);
    }
  }
  if (event.kind === "draft.created") {
    refreshActions();
  }
}

function renderActions() {
  els.actionGrid.innerHTML = "";
  for (const action of state.actions) {
    const card = document.createElement("article");
    card.className = "action-card";
    card.classList.toggle("is-selected", state.selectedAction?.name === action.name);
    card.innerHTML = `
      <div class="action-title">
        <span>${escapeHtml(action.title)}</span>
        <span class="category-chip">${escapeHtml(action.category)}</span>
      </div>
      <p>${escapeHtml(action.description || "")}</p>
      <div class="card-actions">
        <button type="button" data-act="play">▶</button>
        <button type="button" data-act="edit">Edit</button>
        <button type="button" data-act="delete">Delete</button>
      </div>
    `;
    card.querySelector('[data-act="play"]').addEventListener("click", (event) => {
      event.stopPropagation();
      state.activeAction = action.title || action.name;
      els.voiceState.textContent = `playing ${action.title}`;
      api("/api/actions/run", { name: action.name }).catch((error) => {
        state.activeAction = "";
        showVoiceError(error);
      });
    });
    card.querySelector('[data-act="edit"]').addEventListener("click", (event) => {
      event.stopPropagation();
      loadAction(action);
      renderActions();
    });
    card.querySelector('[data-act="delete"]').addEventListener("click", async (event) => {
      event.stopPropagation();
      if (action.category === "system") return;
      await deleteAction(action.name);
    });
    card.addEventListener("click", () => {
      loadAction(action);
      renderActions();
    });
    els.actionGrid.appendChild(card);
  }
}

async function deleteAction(name) {
  const data = await api("/api/actions/delete", { name });
  state.actions = data.actions;
  if (state.selectedAction?.name === name) {
    state.selectedAction = null;
    if (state.actions.length) loadAction(state.actions[0]);
  }
  renderActions();
}

function loadAction(action) {
  state.selectedAction = structuredClone(action);
  state.selectedFrame = 0;
  normalizeActionForEditor(state.selectedAction);
  els.actionNameInput.value = action.name;
  renderFrames();
  renderJointEditor();
}

function renderFrames() {
  const action = state.selectedAction;
  els.frameList.innerHTML = "";
  if (!action) return;
  action.frames.forEach((frame, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "frame-pill";
    button.classList.toggle("is-active", index === state.selectedFrame);
    button.textContent = `Frame ${index + 1}`;
    button.addEventListener("click", () => {
      state.selectedFrame = index;
      renderFrames();
      renderJointEditor();
    });
    els.frameList.appendChild(button);
  });
}

function renderJointEditor() {
  const action = state.selectedAction;
  els.jointEditor.innerHTML = "";
  if (!action || !action.frames[state.selectedFrame]) return;
  const frame = action.frames[state.selectedFrame];
  frame.positions = safePositions(frame.positions || HOME_POSITIONS);
  state.joints.forEach((joint, index) => {
    const row = document.createElement("div");
    row.className = "joint-row";
    const value = Number(frame.positions[index] || 0);
    const locked = LOCKED_JOINTS.has(index);
    row.innerHTML = `
      <span>${escapeHtml(joint.name)}</span>
      <input type="range" min="${joint.min_value}" max="${joint.max_value}" step="1" value="${value}" data-joint-index="${index}" ${locked ? "disabled" : ""}>
      <input type="number" min="${joint.min_value}" max="${joint.max_value}" step="1" value="${Math.round(value)}" data-joint-index="${index}" ${locked ? "disabled" : ""}>
    `;
    const range = row.querySelector('input[type="range"]');
    const number = row.querySelector('input[type="number"]');
    const update = (nextValue) => {
      const clamped = Math.max(joint.min_value, Math.min(joint.max_value, Number(nextValue) || 0));
      frame.positions[index] = clamped;
      frame.positions = safePositions(frame.positions);
      range.value = frame.positions[index];
      number.value = Math.round(frame.positions[index]);
    };
    range.addEventListener("input", () => update(range.value));
    number.addEventListener("input", () => update(number.value));
    els.jointEditor.appendChild(row);
  });
}

function addFrame() {
  const action = ensureAction();
  syncCurrentFrameFromInputs();
  const current = action.frames[state.selectedFrame]?.positions || state.positions;
  action.frames.splice(state.selectedFrame + 1, 0, {
    positions: safePositions(current),
    speed: 112,
    hold_sec: 0.22,
  });
  state.selectedFrame += 1;
  renderFrames();
  renderJointEditor();
}

function deleteFrame() {
  const action = ensureAction();
  if (action.frames.length <= 1) return;
  action.frames.splice(state.selectedFrame, 1);
  state.selectedFrame = Math.max(0, state.selectedFrame - 1);
  renderFrames();
  renderJointEditor();
}

async function previewFrame() {
  const action = ensureAction();
  syncCurrentFrameFromInputs();
  const frame = action.frames[state.selectedFrame];
  await api("/api/joints", { positions: frame.positions, speed: frame.speed || 110, duration: frame.hold_sec || 0.2 });
}

async function saveAction() {
  const action = ensureAction();
  syncCurrentFrameFromInputs();
  action.name = slugify(els.actionNameInput.value || "custom_action");
  if (!action.title || action.title === "AI Draft") {
    action.title = action.name.replaceAll("_", " ");
  }
  action.category = action.category === "draft" ? "custom" : action.category;
  normalizeActionForEditor(action);
  const data = await api("/api/actions/save", { action });
  state.actions = data.actions;
  loadAction(data.action);
  renderActions();
}

async function createDraft() {
  const prompt = els.aiPrompt.value.trim();
  if (!prompt) return;
  const data = await api("/api/actions/draft", { prompt });
  state.actions = data.actions;
  loadAction(data.action);
  renderActions();
}

async function saveApiKey() {
  const apiKey = els.apiKeyInput.value.trim();
  if (!apiKey) return;
  await api("/api/config", { qwen: { api_key: apiKey } });
  els.apiKeyInput.value = "";
  els.voiceState.textContent = "key saved";
  await refreshStatus();
}

function ensureAction() {
  if (!state.selectedAction) {
    state.selectedAction = {
      name: "custom_action",
      title: "Custom Action",
      category: "custom",
      aliases: [],
      frames: [{ positions: safePositions(state.positions), speed: 110, hold_sec: 0.2 }],
    };
  }
  return state.selectedAction;
}

function syncCurrentFrameFromInputs() {
  const action = state.selectedAction;
  const frame = action?.frames?.[state.selectedFrame];
  if (!frame) return;
  const next = [...(frame.positions || HOME_POSITIONS)];
  els.jointEditor.querySelectorAll('input[type="number"][data-joint-index]').forEach((input) => {
    const index = Number(input.dataset.jointIndex);
    if (Number.isInteger(index) && index >= 0 && index < 17) {
      next[index] = Number(input.value) || 0;
    }
  });
  frame.positions = safePositions(next);
}

function normalizeActionForEditor(action) {
  if (!action) return action;
  action.frames = (action.frames || []).map((frame) => ({
    ...frame,
    positions: safePositions(frame.positions || HOME_POSITIONS),
  }));
  return action;
}

function safePositions(values) {
  const positions = Array.from({ length: 17 }, (_, index) => Number(values?.[index] ?? HOME_POSITIONS[index] ?? 0) || 0);
  positions[0] = Math.max(58, positions[0]);
  positions[1] = Math.max(80, positions[1]);
  positions[2] = Math.max(160, positions[2]);
  positions[3] = Math.min(64, positions[3]);
  for (const [index, value] of LOCKED_JOINTS) positions[index] = value;
  return positions;
}

async function toggleRecording() {
  if (state.recording) {
    await stopRecording();
  } else {
    await startRecording();
  }
}

async function startRecording() {
  try {
    const session = await api("/api/voice/start", {});
    if (!session.session_id) {
      els.voiceState.textContent = session.message || "voice unavailable";
      return;
    }
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    const audioContext = new AudioContext();
    const source = audioContext.createMediaStreamSource(stream);
    const processor = audioContext.createScriptProcessor(4096, 1, 1);
    state.voiceSession = session.session_id;
    state.audio = { stream, audioContext, source, processor };
    state.recording = true;
    state.lastVoiceAt = performance.now();
    els.micButton.classList.add("is-recording");
    els.voiceState.textContent = "listening";
    processor.onaudioprocess = (event) => {
      if (!state.recording) return;
      const input = event.inputBuffer.getChannelData(0);
      const rms = Math.sqrt(input.reduce((sum, value) => sum + value * value, 0) / input.length);
      if (rms > 0.012) state.lastVoiceAt = performance.now();
      const pcm16 = downsampleToPcm16(input, audioContext.sampleRate, 16000);
      postAudioChunk(arrayBufferToBase64(pcm16.buffer));
      if (performance.now() - state.lastVoiceAt > 2400) stopRecording();
    };
    source.connect(processor);
    processor.connect(audioContext.destination);
  } catch (error) {
    showVoiceError(error);
  }
}

async function postAudioChunk(audio) {
  try {
    await api("/api/voice/chunk", { session_id: state.voiceSession, audio });
  } catch {
    return;
  }
}

async function stopRecording() {
  state.recording = false;
  els.micButton.classList.remove("is-recording");
  const audio = state.audio;
  state.audio = null;
  if (audio) {
    try {
      audio.processor.disconnect();
      audio.source.disconnect();
      audio.stream.getTracks().forEach((track) => track.stop());
      await audio.audioContext.close();
    } catch {
      return;
    }
  }
  if (state.voiceSession) {
    await api("/api/voice/stop", { session_id: state.voiceSession }).catch(() => {});
    state.voiceSession = "";
  }
  els.voiceState.textContent = "idle";
}

function downsampleToPcm16(buffer, inputRate, outputRate) {
  if (inputRate === outputRate) {
    return floatToPcm16(buffer);
  }
  const ratio = inputRate / outputRate;
  const length = Math.floor(buffer.length / ratio);
  const result = new Float32Array(length);
  for (let i = 0; i < length; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.floor((i + 1) * ratio);
    let sum = 0;
    let count = 0;
    for (let j = start; j < end && j < buffer.length; j++) {
      sum += buffer[j];
      count += 1;
    }
    result[i] = count ? sum / count : 0;
  }
  return floatToPcm16(result);
}

function floatToPcm16(buffer) {
  const output = new Int16Array(buffer.length);
  for (let i = 0; i < buffer.length; i++) {
    const value = Math.max(-1, Math.min(1, buffer[i]));
    output[i] = value < 0 ? value * 0x8000 : value * 0x7fff;
  }
  return output;
}

function arrayBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.byteLength; i++) binary += String.fromCharCode(bytes[i]);
  return btoa(binary);
}

function drawLoop(time) {
  updateDisplayPositions(time);
  if (viewers.life) {
    viewers.life.setJointPositions(state.displayPositions);
    viewers.life.render(time);
  } else {
    drawScene(els.lifeCanvas, state.displayPositions, true, time);
  }
  if (viewers.studio) {
    viewers.studio.setJointPositions(currentStudioPositions());
    viewers.studio.render(time);
  } else {
    drawScene(els.studioCanvas, currentStudioPositions(), false, time);
  }
  requestAnimationFrame(drawLoop);
}

function setMotionTarget(positions, smooth = true) {
  if (!Array.isArray(positions)) return;
  const next = positions.map((value) => Number(value) || 0);
  state.positions = next;
  if (!smooth) state.displayPositions = [...next];
}

function updateDisplayPositions(time) {
  if (!state.lastDrawTime) state.lastDrawTime = time;
  const dt = Math.min(80, Math.max(0, time - state.lastDrawTime));
  state.lastDrawTime = time;
  const alpha = 1 - Math.exp(-dt / 115);
  state.displayPositions = state.displayPositions.map((value, index) => {
    const target = state.positions[index] ?? 0;
    const next = value + (target - value) * alpha;
    return Math.abs(next - target) < 0.03 ? target : next;
  });
}

function currentStudioPositions() {
  return state.activeAction ? state.displayPositions : currentEditorPositions();
}

function currentEditorPositions() {
  const frame = state.selectedAction?.frames?.[state.selectedFrame];
  return safePositions(frame?.positions || state.positions);
}

function drawScene(canvas, positions, large, time) {
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const width = Math.max(1, Math.floor(rect.width * dpr));
  const height = Math.max(1, Math.floor(rect.height * dpr));
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, rect.width, rect.height);
  drawWater(ctx, rect.width, rect.height, large, time);
  drawPuppetHand(ctx, rect.width, rect.height, positions, large, time);
}

function drawWater(ctx, width, height, large, time) {
  const centerX = width / 2;
  const centerY = large ? height * 0.55 : height * 0.58;
  const waveCount = large ? 9 : 5;
  ctx.save();
  ctx.globalAlpha = large ? 0.45 : 0.32;
  ctx.strokeStyle = "rgba(98, 213, 200, 0.28)";
  ctx.lineWidth = 1;
  for (let i = 0; i < waveCount; i++) {
    const phase = (time / 1500 + i * 0.37) % 1;
    const radius = (large ? 80 : 24) + i * (large ? 54 : 17) + phase * (large ? 24 : 8);
    ctx.beginPath();
    ctx.ellipse(centerX, centerY, radius * 1.8, radius * 0.34, 0, 0, Math.PI * 2);
    ctx.stroke();
  }
  state.ripples = state.ripples.filter((ripple) => time - ripple.time < 1600);
  for (const ripple of state.ripples) {
    const age = (time - ripple.time) / 1600;
    ctx.globalAlpha = (1 - age) * 0.55;
    ctx.strokeStyle = ripple.color;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.ellipse(centerX, centerY, ripple.radius + age * 260, (ripple.radius + age * 260) * 0.24, 0, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.restore();
}

function drawPuppetHand(ctx, width, height, positions, large, time) {
  const cx = width / 2;
  const cy = large ? height * 0.58 : height * 0.64;
  const scale = Math.min(width, height) * (large ? 0.34 : 0.43);
  ctx.save();
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  const wrist = positions[16] / 1000;
  ctx.translate(cx, cy);
  ctx.rotate(wrist * 0.18);
  drawPalm(ctx, scale, large);
  const headOffset = ((positions[8] + positions[11]) / 360 - 0.2) * scale * 0.22;
  drawPuppetHead(ctx, scale, headOffset, time);
  drawFinger(ctx, -0.28 * scale, -0.22 * scale, -Math.PI * 0.72, positions[4], positions[5], positions[6], scale, "#d6a85a");
  drawFinger(ctx, -0.08 * scale, -0.34 * scale, -Math.PI * 0.58, positions[7], positions[8], positions[9], scale, "#f3eee5");
  drawFinger(ctx, 0.1 * scale, -0.34 * scale, -Math.PI * 0.43, positions[10], positions[11], positions[12], scale, "#f3eee5");
  drawFinger(ctx, 0.28 * scale, -0.22 * scale, -Math.PI * 0.3, positions[13], positions[14], positions[15], scale, "#ee7d62");
  const thumbEnd = drawFinger(ctx, -0.36 * scale, 0.02 * scale, -Math.PI * 0.96, positions[2] - 90, positions[0], positions[1], scale * 0.86, "#62d5c8", true);
  drawMicrophone(ctx, thumbEnd.x, thumbEnd.y, scale);
  ctx.restore();
}

function drawPalm(ctx, scale) {
  ctx.save();
  const w = scale * 0.54;
  const h = scale * 0.62;
  ctx.fillStyle = "rgba(38, 35, 31, 0.96)";
  ctx.strokeStyle = "rgba(243, 238, 229, 0.22)";
  ctx.lineWidth = Math.max(2, scale * 0.01);
  roundedRect(ctx, -w / 2, -h / 2, w, h, scale * 0.08);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = "rgba(214, 168, 90, 0.16)";
  roundedRect(ctx, -w * 0.3, -h * 0.1, w * 0.6, h * 0.34, scale * 0.04);
  ctx.fill();
  ctx.restore();
}

function drawPuppetHead(ctx, scale, yOffset, time) {
  ctx.save();
  ctx.translate(0, -scale * 0.62 + yOffset);
  ctx.fillStyle = "rgba(243, 238, 229, 0.92)";
  ctx.strokeStyle = "rgba(18, 17, 15, 0.42)";
  ctx.lineWidth = Math.max(2, scale * 0.01);
  ctx.beginPath();
  ctx.ellipse(0, 0, scale * 0.18, scale * 0.14, Math.sin(time / 900) * 0.04, 0, Math.PI * 2);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = "#171513";
  ctx.beginPath();
  ctx.arc(-scale * 0.055, -scale * 0.015, scale * 0.012, 0, Math.PI * 2);
  ctx.arc(scale * 0.055, -scale * 0.015, scale * 0.012, 0, Math.PI * 2);
  ctx.fill();
  ctx.strokeStyle = "rgba(238, 125, 98, 0.9)";
  ctx.beginPath();
  ctx.arc(0, scale * 0.025, scale * 0.05, 0.12 * Math.PI, 0.88 * Math.PI);
  ctx.stroke();
  ctx.restore();
}

function drawFinger(ctx, x, y, baseAngle, side, mcp, pip, scale, color, thumb = false) {
  const sideAngle = side * 0.011;
  const bendA = (mcp / 180) * (thumb ? 1.05 : 1.22);
  const bendB = (pip / 180) * 0.95;
  const len1 = scale * (thumb ? 0.24 : 0.3);
  const len2 = scale * (thumb ? 0.2 : 0.26);
  const a1 = baseAngle + sideAngle + bendA * 0.65;
  const p1 = { x, y };
  const p2 = { x: p1.x + Math.cos(a1) * len1, y: p1.y + Math.sin(a1) * len1 };
  const a2 = a1 + bendB * 0.62;
  const p3 = { x: p2.x + Math.cos(a2) * len2, y: p2.y + Math.sin(a2) * len2 };
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = Math.max(8, scale * 0.045);
  ctx.globalAlpha = 0.92;
  ctx.beginPath();
  ctx.moveTo(p1.x, p1.y);
  ctx.lineTo(p2.x, p2.y);
  ctx.lineTo(p3.x, p3.y);
  ctx.stroke();
  ctx.strokeStyle = "rgba(18, 17, 15, 0.38)";
  ctx.lineWidth = Math.max(2, scale * 0.012);
  ctx.beginPath();
  ctx.moveTo(p1.x, p1.y);
  ctx.lineTo(p2.x, p2.y);
  ctx.lineTo(p3.x, p3.y);
  ctx.stroke();
  ctx.restore();
  return p3;
}

function drawMicrophone(ctx, x, y, scale) {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(-0.35);
  ctx.fillStyle = "#171513";
  roundedRect(ctx, -scale * 0.025, -scale * 0.02, scale * 0.13, scale * 0.04, scale * 0.02);
  ctx.fill();
  ctx.fillStyle = "#62d5c8";
  ctx.beginPath();
  ctx.arc(scale * 0.12, 0, scale * 0.044, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

function roundedRect(ctx, x, y, w, h, r) {
  const radius = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.arcTo(x + w, y, x + w, y + h, radius);
  ctx.arcTo(x + w, y + h, x, y + h, radius);
  ctx.arcTo(x, y + h, x, y, radius);
  ctx.arcTo(x, y, x + w, y, radius);
  ctx.closePath();
}

function addRipple() {
  const now = performance.now();
  const last = state.ripples[state.ripples.length - 1];
  if (last && now - last.time < 280) return;
  state.ripples.push({
    time: now,
    radius: 40 + Math.random() * 32,
    color: Math.random() > 0.5 ? "rgba(98, 213, 200, 0.55)" : "rgba(214, 168, 90, 0.48)",
  });
}

function showVoiceError(error) {
  els.voiceState.textContent = String(error.message || error).slice(0, 34);
}

function slugify(value) {
  return String(value)
    .trim()
    .toLowerCase()
    .replace(/\s+/g, "_")
    .replace(/[^\w\u4e00-\u9fa5-]/g, "_")
    .replace(/_+/g, "_") || "custom_action";
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

boot();
