"use strict";

const $ = id => document.getElementById(id);
let state;
let session;
let turns = [];
let workspace = "chat";
let busy = false;
let take = null;
let editingVoice = "";
let editingPrompt = "";
let clip = null;
let draft = null;
let context;
let analyser;
let micAnalyser;
let speaker;
let capture;
let captureSetup;
let activity = "Ready";

async function request(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    throw new Error(detail.error || "The local studio did not respond.");
  }
  return response;
}

async function get(route) {
  return (await request("/api/" + route)).json();
}

async function post(route, params = {}, audio) {
  const path = "/api/" + route + (audio ? "?" + new URLSearchParams(params) : "");
  return (await request(path, {
    method: "POST",
    headers: {"Content-Type": audio ? "audio/wav" : "application/json"},
    body: audio || JSON.stringify(params)
  })).json();
}

function status(message) {
  activity = message;
  $("activity").textContent = message;
}

function notify(message, error = false) {
  const target = $("voice-dialog").open ? $("reference-status")
    : $("prompt-dialog").open ? $("prompt-status") : $("notice");
  target.textContent = message;
  target.classList.toggle("error", error);
}

function updateControls() {
  const locked = busy || !!capture;
  for (const id of ["voice", "provider", "model", "save-model", "template", "session", "new-chat", "delete-chat",
    "edit-voice", "new-voice", "edit-prompt", "new-prompt", "send", "generate", "voice-name", "reference-text",
    "reference-file", "save-voice", "close-voice", "save-prompt", "close-prompt"]) $(id).disabled = locked;
  $("edit-voice").disabled ||= !state?.voice;
  $("replay").disabled = locked || !turns.length || !state?.voice;
  $("play-take").disabled = locked || !take;
  $("export").hidden = !take;
  $("take-waveform").hidden = !take;
  $("record-chat").disabled = busy || (!!capture && capture.kind !== "chat");
  $("record-reference").disabled = busy || (!!capture && capture.kind !== "reference");
  $("record-chat").textContent = capture?.kind === "chat" ? "Stop and send" : "Record message";
  $("record-reference").textContent = capture?.kind === "reference" ? "Stop recording" : "Record reference";
  for (const id of ["preview-reference", "transcribe-reference", "trim-start", "trim-end"]) $(id).disabled = locked || !clip;
  $("apply-trim").disabled = locked || !clip || trimUnchanged();
}

async function task(operation, initial = "Working") {
  if (busy) return;
  busy = true;
  notify("");
  status(initial);
  updateControls();
  const progress = setInterval(async () => {
    try {
      const current = await get("status");
      if (busy && current.status) status(current.status);
    } catch {}
  }, 500);
  try {
    await operation();
  } catch (error) {
    notify(error.message, true);
  } finally {
    clearInterval(progress);
    busy = false;
    if (!speaker && !capture) status("Ready");
    updateControls();
  }
}

function options(element, values, selected, empty) {
  const choices = values.map(([value, label]) => new Option(label, value));
  if (!choices.length && empty) choices.push(new Option(empty, ""));
  element.replaceChildren(...choices);
  if (choices.some(item => item.value === String(selected))) element.value = selected;
}

async function refresh(selectedTemplate = $("template").value) {
  state = await get("state");
  options($("voice"), state.voices.map(item => [item.name, item.name]), state.voice, "Choose a voice");
  options($("template"), state.templates.map(item => [item.key, item.title]), selectedTemplate);
  options($("provider"), state.providers.map(item => [item.id, item.label]), state.provider);
  $("monitor-voice").textContent = state.voice || "No voice selected";
  showProvider();
  updateControls();
}

function showProvider() {
  const provider = state.providers.find(item => item.id === $("provider").value);
  $("model").value = state.models[provider.id] || provider.model;
  $("provider-key").textContent = provider.configured ? "API key configured" : `Set ${provider.key} in .env, then restart`;
}

async function saveProvider() {
  try {
    await post("provider", {provider: $("provider").value, model: $("model").value});
  } finally {
    await refresh();
  }
}

function conversation() {
  return {template: $("template").value, session};
}

async function loadSessions(create = false) {
  const list = await post("sessions", {template: $("template").value, new: create});
  session = list.id;
  options($("session"), list.sessions.map(item => [item, `Conversation ${item}`]), session);
  await loadHistory();
}

async function loadHistory() {
  const data = await get("history?" + new URLSearchParams(conversation()));
  turns = data.turns;
  const panel = $("messages");
  panel.replaceChildren();
  if (!turns.length) {
    const empty = document.createElement("small");
    empty.textContent = "Start a conversation with your microphone or a typed message.";
    panel.append(empty);
  }
  for (const [question, answer] of turns) {
    for (const [role, text] of [["You", question], ["Assistant", answer]]) {
      const bubble = document.createElement("article");
      bubble.className = role === "You" ? "bubble user" : "bubble";
      const label = document.createElement("small");
      const body = document.createElement("p");
      label.textContent = role;
      body.textContent = text;
      bubble.append(label, body);
      panel.append(bubble);
    }
  }
  panel.scrollTop = panel.scrollHeight;
  updateControls();
}

function audioContext() {
  if (!context) {
    context = new AudioContext();
    analyser = context.createAnalyser();
    analyser.fftSize = 512;
    analyser.connect(context.destination);
  }
  return context;
}

function stopAudio() {
  if (speaker) {
    speaker.onended = null;
    speaker.stop();
    speaker.disconnect();
    speaker = null;
  }
  $("stop-audio").disabled = true;
  if (!busy && !capture) status("Ready");
}

async function play(buffer, message = "Speaking") {
  stopAudio();
  const ctx = audioContext();
  await ctx.resume();
  const source = ctx.createBufferSource();
  source.buffer = buffer;
  source.connect(analyser);
  source.onended = () => {
    if (speaker === source) {
      speaker = null;
      $("stop-audio").disabled = true;
      source.disconnect();
      if (!busy && !capture) status("Ready");
    }
  };
  speaker = source;
  source.start();
  $("stop-audio").disabled = false;
  status(message);
}

async function playTake(name) {
  const response = await request("/api/clip/" + name);
  await play(await audioContext().decodeAudioData(await response.arrayBuffer()));
}

function wavBlob(blocks, rate) {
  const count = blocks.reduce((total, block) => total + block.length, 0);
  const file = new ArrayBuffer(44 + count * 2);
  const view = new DataView(file);
  const label = (offset, text) => {
    for (let i = 0; i < text.length; i++) view.setUint8(offset + i, text.charCodeAt(i));
  };
  label(0, "RIFF"); view.setUint32(4, file.byteLength - 8, true); label(8, "WAVE");
  label(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true);
  view.setUint16(22, 1, true); view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  label(36, "data"); view.setUint32(40, count * 2, true);
  let offset = 44;
  for (const block of blocks) for (const value of block) {
    const clamped = Math.max(-1, Math.min(1, value));
    view.setInt16(offset, clamped * (clamped < 0 ? 32768 : 32767), true);
    offset += 2;
  }
  return new Blob([file], {type: "audio/wav"});
}

async function record(kind) {
  if (capture) {
    if (capture.kind === kind) await stopRecording();
    return;
  }
  await task(async () => {
    stopAudio();
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("Microphone access requires a supported browser on the local studio address.");
    const ctx = audioContext();
    await ctx.resume();
    captureSetup ||= ctx.audioWorklet.addModule("/capture.js").catch(error => {
      captureSetup = null;
      throw error;
    });
    await captureSetup;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {channelCount: 1, echoCancellation: true, noiseSuppression: true}
      });
    } catch {
      throw new Error("Could not open the microphone. Check browser permissions and the selected input device.");
    }
    let input;
    let worklet;
    try {
      input = ctx.createMediaStreamSource(stream);
      worklet = new AudioWorkletNode(ctx, "clip-recorder");
    } catch (error) {
      stream.getTracks().forEach(track => track.stop());
      throw error;
    }
    const mute = ctx.createGain();
    mute.gain.value = 0;
    micAnalyser = ctx.createAnalyser();
    micAnalyser.fftSize = 512;
    input.connect(micAnalyser);
    input.connect(worklet);
    worklet.connect(mute).connect(ctx.destination);
    const blocks = [];
    let finish;
    const done = new Promise(resolve => { finish = resolve; });
    worklet.port.onmessage = event => {
      if (event.data === "done") finish();
      else blocks.push(event.data);
    };
    const timer = setTimeout(stopRecording, kind === "reference" ? 15000 : 60000);
    capture = {kind, stream, input, worklet, mute, blocks, done, timer, rate: ctx.sampleRate};
    status(kind === "reference" ? "Recording reference" : "Listening");
  }, "Opening microphone");
}

async function stopRecording() {
  const recording = capture;
  if (!recording || busy) return;
  await task(async () => {
    clearTimeout(recording.timer);
    recording.worklet.port.postMessage("stop");
    await Promise.race([recording.done, new Promise(resolve => setTimeout(resolve, 500))]);
    recording.stream.getTracks().forEach(track => track.stop());
    recording.input.disconnect();
    recording.worklet.disconnect();
    recording.mute.disconnect();
    capture = null;
    micAnalyser = null;
    $("mic-level").value = 0;
    if (!recording.blocks.length) throw new Error("No audio was captured.");
    const wav = wavBlob(recording.blocks, recording.rate);
    if (recording.kind === "reference") {
      await setReference(wav, true);
      await transcribeReference();
    } else await sendTurn("", wav);
  }, "Processing recording");
}

async function sendTurn(text, wav) {
  const settings = conversation();
  try {
    const result = await post("turn", {...settings, text}, wav);
    if (result.voiced) await playTake("reply");
  } finally {
    await loadHistory();
  }
}

async function setReference(wav, replace) {
  const buffer = await audioContext().decodeAudioData(await wav.arrayBuffer());
  clip = buffer;
  if (replace) {
    draft = wav;
    $("reference-text").value = "";
  }
  $("trim-start").max = $("trim-end").max = buffer.duration;
  $("trim-start").value = 0;
  $("trim-end").value = buffer.duration;
  drawReference();
  updateControls();
}

function bounds() {
  return {
    first: Number($("trim-start").value),
    last: Number($("trim-end").value)
  };
}

function trimUnchanged() {
  const {first, last} = bounds();
  return first === 0 && Math.abs((clip?.duration || 0) - last) < .015;
}

function constrainTrim(event) {
  if (!clip) return;
  const {first, last} = bounds();
  const gap = Math.min(0.25, clip.duration);
  if (last - first < gap) {
    if (event.target.id === "trim-start") $("trim-start").value = Math.max(0, last - gap);
    else $("trim-end").value = Math.min(clip.duration, first + gap);
  }
  drawReference();
  updateControls();
}

async function transcribeReference() {
  if (!clip) throw new Error("Record or import a reference first.");
  const wav = draft || await (await request("/api/reference?" + new URLSearchParams({name: editingVoice}))).blob();
  const result = await post("transcribe", {}, wav);
  $("reference-text").value = result.text;
  notify("Check that the transcript matches the recording before saving.");
}

async function showVoice(name = "") {
  editingVoice = name;
  clip = draft = null;
  const item = state.voices.find(voice => voice.name === name);
  $("voice-dialog-title").textContent = name ? "Edit voice preset" : "New voice preset";
  $("voice-name").value = name;
  $("reference-text").value = item?.transcript || "";
  $("reference-file").value = "";
  $("reference-status").textContent = "";
  $("voice-dialog").showModal();
  drawReference();
  updateControls();
  if (name) {
    await task(async () => {
      const response = await request("/api/reference?" + new URLSearchParams({name}));
      await setReference(await response.blob(), false);
    }, "Loading reference");
  }
}

function openPrompt(item) {
  editingPrompt = item && item.key !== "assistant" ? item.key : "";
  $("prompt-name").value = item?.key === "assistant" ? "Assistant copy" : item?.title || "";
  $("prompt-text").value = item?.prompt || "";
  $("prompt-status").textContent = "";
  $("prompt-dialog").showModal();
}

function surface(canvas) {
  const {width, height} = canvas.getBoundingClientRect();
  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  const w = Math.round(width * ratio);
  const h = Math.round(height * ratio);
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
  const drawing = canvas.getContext("2d");
  drawing.setTransform(ratio, 0, 0, ratio, 0, 0);
  drawing.clearRect(0, 0, width, height);
  return {drawing, width, height};
}

function drawReference() {
  const {first, last} = bounds();
  if (!clip) {
    surface($("waveform"));
    $("reference-range").textContent = "Record or import a clip to preview and trim it.";
    return;
  }
  $("reference-range").textContent = `${first.toFixed(2)}–${last.toFixed(2)} s of ${clip.duration.toFixed(2)} s`;
  drawWaveform($("waveform"), clip, first / clip.duration, last / clip.duration);
}

function drawWaveform(canvas, buffer, left = 0, right = 1) {
  const {drawing, width, height} = surface(canvas);
  if (!buffer || !width) return;
  drawing.fillStyle = "#28264e";
  drawing.fillRect(width * left, 0, width * (right - left), height);
  const samples = buffer.getChannelData(0);
  const step = Math.max(1, Math.floor(samples.length / width));
  for (let x = 0; x < width; x += 2) {
    const start = Math.floor(x / width * samples.length);
    let peak = 0;
    for (let index = start; index < Math.min(samples.length, start + step); index += Math.max(1, Math.floor(step / 60))) {
      peak = Math.max(peak, Math.abs(samples[index]));
    }
    const size = Math.max(1, peak * (height - 8));
    drawing.fillStyle = x >= left * width && x <= right * width ? "#b1aaff" : "#5f6483";
    drawing.fillRect(x, (height - size) / 2, 1, size);
  }
}

const points = Array.from({length: 550}, (_, i) => {
  const y = 1 - 2 * (i + .5) / 550;
  const ring = Math.sqrt(1 - y * y);
  const azimuth = Math.PI * (3 - Math.sqrt(5)) * i;
  return [Math.cos(azimuth) * ring, y, Math.sin(azimuth) * ring];
});
const sample = new Float32Array(512);
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
let energy = 0;

function animate(time) {
  const {drawing, width, height} = surface($("sphere"));
  const input = capture ? micAnalyser : speaker ? analyser : null;
  let rms = 0;
  let peak = 0;
  if (input) {
    input.getFloatTimeDomainData(sample);
    for (const value of sample) {
      rms += value * value;
      peak = Math.max(peak, Math.abs(value));
    }
    rms = Math.min(1, Math.sqrt(rms / sample.length) * 4.2);
  }
  if (capture?.kind === "reference") $("mic-level").value = peak;
  energy += (rms - energy) * (rms > energy ? .35 : .11);
  const angle = reducedMotion.matches ? .45 : time * .00023;
  const c = Math.cos(angle), s = Math.sin(angle);
  const radius = Math.min(width, height) * .35 * (1 + energy * .08);
  const centerX = width / 2, centerY = height / 2;
  if (radius > 2) {
    const dots = points.map(([px, py, pz], index) => {
      const x = px * c - pz * s;
      const depth = px * s + pz * c;
      const y = py * .956 - depth * .293;
      const z = py * .293 + depth * .956;
      const perspective = 3.6 / (3.6 - z);
      const wave = reducedMotion.matches ? 0 : Math.sin(time * .005 + index * .22) * energy * .035;
      const scale = radius * perspective * (1 + wave);
      return {x: centerX + x * scale, y: centerY + y * scale, z, perspective};
    }).sort((a, b) => a.z - b.z);
    const halo = drawing.createRadialGradient(centerX, centerY, 0, centerX, centerY, radius * 1.56);
    halo.addColorStop(0, `rgba(103,94,245,${.10 + energy * .16})`);
    halo.addColorStop(1, "rgba(103,94,245,0)");
    drawing.fillStyle = halo;
    drawing.fillRect(0, 0, width, height);
    for (const dot of dots) {
      const depth = (dot.z + 1) / 2;
      const size = (Math.max(1, radius / 93) + energy * 3.1) * dot.perspective * (.67 + depth * .57);
      drawing.fillStyle = `hsla(${252 - depth * 47 - energy * 18}, 94%, ${64 + depth * 17}%, ${.23 + depth * .67})`;
      drawing.beginPath();
      drawing.arc(dot.x, dot.y, size, 0, Math.PI * 2);
      drawing.fill();
    }
  }
  requestAnimationFrame(animate);
}

for (const button of document.querySelectorAll("[data-workspace]")) {
  button.onclick = () => {
    if (capture) return;
    workspace = button.dataset.workspace;
    $("chat-page").hidden = $("chat-settings").hidden = workspace !== "chat";
    $("speech-page").hidden = workspace !== "speech";
    $("heading").textContent = button.textContent;
    for (const tab of document.querySelectorAll("[data-workspace]")) {
      tab.classList.toggle("active", tab === button);
      tab.setAttribute("aria-pressed", tab === button);
    }
  };
}

$("provider").onchange = () => { showProvider(); task(saveProvider, "Switching provider"); };
$("save-model").onclick = () => task(saveProvider, "Saving model");
$("voice").onchange = () => task(async () => { await post("voice-select", {name: $("voice").value}); await refresh(); });
$("template").onchange = () => task(() => loadSessions());
$("session").onchange = () => task(async () => { session = Number($("session").value); await loadHistory(); });
$("new-chat").onclick = () => task(() => loadSessions(true));
$("delete-chat").onclick = () => {
  if (confirm("Permanently delete this saved conversation?")) task(async () => { await post("delete", conversation()); await loadSessions(); });
};
$("new-prompt").onclick = () => openPrompt();
$("edit-prompt").onclick = () => openPrompt(state.templates.find(template => template.key === $("template").value));
$("close-prompt").onclick = () => $("prompt-dialog").close();
$("save-prompt").onclick = () => task(async () => {
  const item = await post("template", {title: $("prompt-name").value, prompt: $("prompt-text").value, editing: editingPrompt});
  $("prompt-dialog").close();
  await refresh(item.id);
  await loadSessions();
});
$("record-chat").onclick = () => record("chat");
$("record-reference").onclick = () => record("reference");
$("send").onclick = () => task(async () => {
  const text = $("message").value.trim();
  if (!text) throw new Error("Enter a message first.");
  await audioContext().resume();
  await sendTurn(text);
  $("message").value = "";
}, "Sending message");
$("replay").onclick = () => task(async () => { await audioContext().resume(); await post("replay", conversation()); await playTake("reply"); });
$("generate").onclick = () => task(async () => {
  await post("script", {text: $("script").value});
  const response = await request("/api/clip/script");
  take = await audioContext().decodeAudioData(await response.arrayBuffer());
  updateControls();
  drawWaveform($("take-waveform"), take);
  notify("Audio is ready to play or export.");
}, "Generating speech on CUDA");
$("play-take").onclick = () => task(() => play(take));
$("stop-audio").onclick = stopAudio;
$("new-voice").onclick = () => showVoice();
$("edit-voice").onclick = () => showVoice(state.voice);
$("close-voice").onclick = () => { stopAudio(); $("voice-dialog").close(); };
$("reference-file").onchange = () => task(async () => {
  const file = $("reference-file").files[0];
  if (file) {
    await setReference(file, true);
    notify("Transcribe the clip or enter the exact words.");
  }
}, "Loading reference");
$("preview-reference").onclick = () => task(async () => { await play(clip, "Playing reference"); });
$("transcribe-reference").onclick = () => task(transcribeReference, "Transcribing Telugu");
$("trim-start").oninput = $("trim-end").oninput = constrainTrim;
$("apply-trim").onclick = () => task(async () => {
  const {first, last} = bounds();
  const start = Math.round(first * clip.sampleRate);
  const end = Math.round(last * clip.sampleRate);
  const samples = new Float32Array(end - start);
  for (let channel = 0; channel < clip.numberOfChannels; channel++) {
    const values = clip.getChannelData(channel);
    for (let i = start; i < end; i++) samples[i - start] += values[i] / clip.numberOfChannels;
  }
  await setReference(wavBlob([samples], clip.sampleRate), true);
  notify("Trim applied. Transcribe the new clip or enter its exact words.");
}, "Trimming reference");
$("save-voice").onclick = () => task(async () => {
  await post("voice-save", {name: $("voice-name").value, transcript: $("reference-text").value, editing: editingVoice}, draft);
  stopAudio();
  $("voice-dialog").close();
  await refresh();
});
for (const id of ["voice-dialog", "prompt-dialog"]) $(id).oncancel = event => {
  if (busy || capture) event.preventDefault();
  else stopAudio();
};
new ResizeObserver(drawReference).observe($("waveform"));
new ResizeObserver(() => drawWaveform($("take-waveform"), take)).observe($("take-waveform"));
requestAnimationFrame(animate);
task(async () => { await refresh(); await loadSessions(); }, "Opening workspace");
