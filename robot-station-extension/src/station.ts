import type { PanelExtensionContext } from "@foxglove/extension";

type Status = { mode?: string; hardware_enabled?: boolean; comms?: string; ai?: string; vision?: string };
type Config = { prefix: string; lateral: boolean; voiceUrl: string };
const zero = () => ({ linear: { x: 0, y: 0, z: 0 }, angular: { x: 0, y: 0, z: 0 } });
const stringDefinition = { definitions: [{ name: "data", type: "string", isArray: false, isComplex: false }] };
const vectorDefinition = { definitions: ["x", "y", "z"].map((name) => ({ name, type: "float64", isArray: false, isComplex: false })) };
const twistDefinition = { definitions: ["linear", "angular"].map((name) => ({ name, type: "geometry_msgs/msg/Vector3", isArray: false, isComplex: true })) };

export function initStation(context: PanelExtensionContext): () => void {
  const initial = (context.initialState ?? {}) as Partial<Config>;
  const savedVoiceUrl = initial.voiceUrl;
  let config: Config = { prefix: initial.prefix ?? "/station", lateral: initial.lateral ?? false,
    voiceUrl: !savedVoiceUrl || savedVoiceUrl === "wss://100.123.136.69:8443/ws/stream" ? "ws://127.0.0.1:18443/ws/stream" : savedVoiceUrl };
  let status: Status = {};
  let statusAt = 0;
  let imuAt = 0;
  let odomAt = 0;
  let cameraAt = 0;
  let armed = false;
  let command = zero();
  let pan = zero();
  let held = false;
  let activeDriveSuffix: string | undefined;
  let panHeld = false;
  let advertised = false;
  let disposed = false;
  let pendingChat: string | undefined;
  let chatSentAt = 0;
  let fleetMode = false;
  let voiceSocket: WebSocket | undefined;
  let voiceRecorder: MediaRecorder | undefined;
  let voiceStream: MediaStream | undefined;
  let voiceChunks: Blob[] = [];
  let voiceAudioQueue: string[] = [];
  let voicePlaying = false;
  let voiceStopTimer: number | undefined;
  let voiceReconnectTimer: number | undefined;
  let voiceRequestId: string | undefined;
  const root = context.panelElement;
  root.style.height = "100%";
  root.style.overflow = "hidden";
  root.innerHTML = `<style>
    .ub{font:13px system-ui;color:#e4edf4;background:#101921;height:100%;overflow:auto;padding:16px;box-sizing:border-box}
    .ub *{box-sizing:border-box}.ub h2{font-size:18px;margin:0}.ub h3{font-size:13px;text-transform:uppercase;letter-spacing:1px;color:#8da5b8;margin:18px 0 10px}
    .ub header,.ub .row{display:flex;align-items:center;justify-content:space-between;gap:10px}.ub .tag{color:#64dbd5;font-size:11px;border:1px solid #34555e;border-radius:12px;padding:4px 8px}
    .ub .note{color:#9dafbe;font-size:12px;margin:8px 0;line-height:1.5}.ub .error{color:#ffb9a2}
    .ub button,.ub input,.ub select{font:inherit;color:inherit;background:#213342;border:1px solid #405969;border-radius:7px;padding:9px}
    .ub button{cursor:pointer;touch-action:none}.ub button:disabled{opacity:.35;cursor:default}.ub button:active{background:#27645f}
    .ub .pad{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;max-width:290px;margin:8px auto}.ub .stop{background:#652f36}.ub .accent{background:#18534f}
    .ub .telemetry{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:12px}.ub .card{background:#182630;border-radius:9px;padding:12px}.ub .speed{font-size:30px;font-variant-numeric:tabular-nums}
    .ub .horizon{height:94px;position:relative;overflow:hidden;border-radius:8px;background:#263849}.ub .attitude{position:absolute;inset:-100px;background:linear-gradient(#25506d 50%,#795438 50%);transform-origin:center}
    .ub .cross{position:absolute;top:50%;left:20%;right:20%;border-top:2px solid #fff}.ub .angles{font-size:11px;margin-top:8px}
    .ub .messages{height:140px;overflow:auto;background:#0c141b;padding:9px;border-radius:7px;white-space:pre-wrap;overflow-wrap:anywhere}.ub .messages p{margin:5px 0}.ub textarea{width:100%;margin:8px 0;background:#172630;border:1px solid #405969;color:inherit;padding:8px;resize:vertical}
    .ub details{margin-top:18px}.ub label{display:block;margin:8px 0}.ub input[type=text]{width:100%}
  </style><div class="ub">
    <header><h2>UnderBot station</h2><span class="tag" data-id="mode">NO ROBOT DATA</span></header>
    <p class="note" data-id="connection">Waiting for the station heartbeat.</p>
    <div class="telemetry"><div class="card"><div class="note">Measured planar speed</div><div class="speed" data-id="speed">—</div><div class="note">m/s · from odometry</div></div>
    <div class="card"><div class="horizon"><div class="attitude" data-id="attitude"></div><div class="cross"></div></div><div class="angles" data-id="angles">IMU: no data</div></div></div>
    <section data-id="teamPanel" hidden><h3>Team mission</h3>
      <div class="row"><select data-id="teamMission"><option value="run team demo">Cross, swap, meet, home</option><option value="swap places">Swap places</option><option value="rendezvous">Rendezvous</option><option value="both robots return home">Return home</option></select><button class="accent" data-id="runTeam">Run mission</button><button class="stop" data-id="stopTeam">Stop both</button></div>
      <p class="note" data-id="missionState">Ready for a team mission.</p>
      <p class="note">Both robots finish each stage before the next begins. A new mission replaces the current one. An individual goal cancels the mission and parks the teammate.</p>
    </section>
    <h3>Robot movement</h3><label data-id="fleetSelect" hidden>Control <select data-id="robotId"><option value="robot 1">Robot 1</option><option value="robot 2">Robot 2</option></select></label><div class="row"><button class="accent" data-id="arm">Enable controls</button><label>Speed <select data-id="speedSet"><option value="0.05">0.05 m/s</option><option value="0.1" selected>0.10 m/s</option><option value="0.2">0.20 m/s</option></select></label></div>
    <div class="pad"><span></span><button data-drive="F">F ↑</button><span></span><button data-drive="L">L ↶</button><button class="stop" data-id="stop">STOP</button><button data-drive="R">R ↷</button><span></span><button data-drive="B">B ↓</button><span></span></div>
    <p class="note">Hold to move. Release to stop. Left/right turn by default. STOP sends a zero velocity request; it is not a hardware emergency stop.</p>
    <h3>Camera</h3><div class="row"><button class="accent" data-id="cameraOn">Camera ON</button><button class="stop" data-id="cameraOff">Camera OFF</button></div><p class="note" data-id="cameraState">Camera: waiting for status.</p><h3>Camera aim</h3><div class="pad"><span></span><button data-pan="U">U ↑</button><span></span><button data-pan="L">L ←</button><button data-id="cameraStop">Hold</button><button data-pan="R">R →</button><span></span><button data-pan="D">D ↓</button><span></span></div>
    <p class="note">Pan/tilt velocity requests · requires a camera actuator adapter.</p>
    <h3>Communications</h3><button data-id="comms">Request comms ON</button><button data-id="commsOff">Request comms OFF</button><p class="note" data-id="commsState">Audio backend: not connected</p>
    <h3>Navigation simulation</h3><p class="note" data-id="navState">Navigation: no recent status.</p>
    <p class="note" data-id="fleetState" hidden></p>
    <div class="row"><label>X (m)<input data-id="goalX" type="number" step="0.2" value="2" style="width:80px"></label><label>Y (m)<input data-id="goalY" type="number" step="0.2" value="3" style="width:80px"></label><button data-id="goXY">Go to coordinates</button></div>
    <div class="row"><input data-id="waypointName" type="text" placeholder="Waypoint name: desk" maxlength="32"><button data-id="saveXY">Save at X/Y</button></div>
    <p class="note" data-id="waypoints">Saved waypoints: waiting for map.</p><button data-id="spin360">Spin 360°</button><button data-id="navStop" class="stop">Cancel navigation</button>
    <p class="note">Chat: make one full clockwise revolution · back up fifty centimetres · turn around and return to start. Qwen translates varied wording into checked simulation skills. Save locations with save waypoint desk here. Maximum 8 steps. Yellow arrow shows heading.</p>
    <h3>Robot voice</h3><button class="accent" data-id="voiceRecord">Start speaking</button><p class="note" data-id="voiceState">Connecting to desktop Whisper/Kokoro…</p>
    <h3>Robot AI chat</h3><p class="note" data-id="aiBackend">Waiting for AI status.</p><div class="messages" data-id="messages"><p>Ask normally. Qwen selects text reasoning or the current camera.</p></div><textarea data-id="prompt" rows="2" placeholder="Ask about the robot or what it can see…" maxlength="2000"></textarea><button data-id="send">Send</button><p class="note" data-id="chatState">Ask a question or send a simulation goal.</p>
    <p class="note error" data-id="error"></p>
    <details><summary>Topic settings</summary><label>Station namespace<input type="text" data-id="prefix"></label><label><input type="checkbox" data-id="lateral"> Left/right means strafe (holonomic base)</label><label>Local voice bridge<input type="text" data-id="voiceUrl"></label><button data-id="apply">Apply and disable controls</button><p class="note">Telemetry: /imu/data and /odom. Configure other views in their panel settings.</p></details>
  </div>`;
  const el = <T extends HTMLElement = HTMLElement>(id: string) => root.querySelector<T>(`[data-id="${id}"]`)!;
  el<HTMLInputElement>("prefix").value = config.prefix;
  el<HTMLInputElement>("voiceUrl").value = config.voiceUrl;
  el<HTMLInputElement>("lateral").checked = config.lateral;
  const text = (id: string, value: string) => { el(id).textContent = value; };
  const fresh = () => Date.now() - statusAt < 1800;
  const canPublish = () => !!context.publish && !!context.advertise && fresh();
  const canMove = () => canPublish() && armed && (status.mode === "demo" || status.hardware_enabled === true);
  function advertise() {
    if (advertised || !context.advertise) { return; }
    for (const suffix of ["cmd_vel", "robot_1/cmd_vel", "robot_2/cmd_vel", "camera_cmd"]) {
      context.advertise(`${config.prefix}/${suffix}`, "geometry_msgs/msg/Twist", {
        datatypes: new Map([["geometry_msgs/msg/Vector3", vectorDefinition], ["geometry_msgs/msg/Twist", twistDefinition]]),
      });
    }
    for (const suffix of ["comms/request", "ai/request", "camera/request"]) {
      context.advertise(`${config.prefix}/${suffix}`, "std_msgs/msg/String", { datatypes: new Map([["std_msgs/msg/String", stringDefinition]]) });
    }
    advertised = true;
  }
  function publish(suffix: string, msg: unknown) {
    if (!context.publish || !context.advertise) { return; }
    try { advertise(); context.publish(`${config.prefix}/${suffix}`, msg); }
    catch (err) { text("error", `Publish failed: ${String(err)}`); armed = false; held = false; panHeld = false; }
  }
  const selectedDriveSuffix = () => fleetMode ? `${el<HTMLSelectElement>("robotId").value.replace(" ", "_")}/cmd_vel` : "cmd_vel";
  function stop() {
    const driveSuffix = activeDriveSuffix ?? selectedDriveSuffix();
    held = false; panHeld = false; command = zero(); pan = zero();
    if (advertised) { publish(driveSuffix, command); publish("camera_cmd", pan); }
    activeDriveSuffix = undefined;
  }
  function refresh() {
    if (!fresh()) { if (armed || held || panHeld) { stop(); } armed = false; }
    text("mode", !fresh() ? "NO ROBOT DATA" : status.mode === "demo" ? "SYNTHETIC DEMO" : status.hardware_enabled ? "HARDWARE ENABLED" : "HARDWARE DISABLED");
    text("connection", fresh() ? "Station heartbeat received" : "Waiting for /station/status. Connect to ws://100.123.136.69:8765.");
    el<HTMLButtonElement>("arm").disabled = !canPublish() || !(status.mode === "demo" || status.hardware_enabled);
    text("arm", armed ? "Disable controls" : "Enable controls");
    root.querySelectorAll<HTMLButtonElement>("[data-drive], [data-pan]").forEach((b) => { b.disabled = !canMove(); });
    el<HTMLButtonElement>("comms").disabled = !canPublish(); el<HTMLButtonElement>("commsOff").disabled = !canPublish();
    el<HTMLButtonElement>("cameraOn").disabled = !canPublish();
    el<HTMLButtonElement>("cameraOff").disabled = !canPublish();
    for (const id of ["send","goXY","saveXY","spin360","runTeam"]) { el<HTMLButtonElement>(id).disabled = !canPublish() || !!pendingChat; }
    el<HTMLButtonElement>("stopTeam").disabled = !canPublish();
    if (fleetMode) { for (const id of ["saveXY", "spin360"]) { el<HTMLButtonElement>(id).disabled = true; } }
    el<HTMLButtonElement>("navStop").disabled = !canPublish();
    if (Date.now() - imuAt > 1800) { text("angles", "IMU: no recent valid orientation"); el("attitude").style.opacity = "0.25"; }
    if (Date.now() - odomAt > 1800) { text("speed", "—"); }
    if (pendingChat && Date.now() - chatSentAt > 180000) { pendingChat = undefined; text("chatState", "No response. Check the AI backend."); }
    text("aiBackend", fresh() ? `Qwen: ${status.ai ?? "not configured"} · Vision: ${status.vision ?? "not configured"}` : "AI: no recent station status");
    text("commsState", fresh() ? `Audio backend: ${status.comms ?? "not configured"}` : "Audio backend: no recent status");
    if (Date.now() - cameraAt > 2500) { text("cameraState", "Camera: no recent status"); }
  }
  function subscribe() { context.subscribe(["/imu/data", "/odom", "/camera/emeet/status", `${config.prefix}/status`, `${config.prefix}/ai/response`, `${config.prefix}/nav/status`].map((topic) => ({ topic }))); }
  function chatLine(value: string) { const p = document.createElement("p"); p.textContent = value; el("messages").append(p); while (el("messages").children.length > 40) { el("messages").firstElementChild?.remove(); } el("messages").scrollTop = el("messages").scrollHeight; }

  function setVoiceState(value: string) { text("voiceState", value); }
  function playNextVoice() {
    const audio = voiceAudioQueue.shift();
    if (!audio) { voicePlaying = false; return; }
    voicePlaying = true;
    const player = new Audio(`data:audio/wav;base64,${audio}`);
    player.onended = playNextVoice;
    player.onerror = playNextVoice;
    void player.play().catch(() => { setVoiceState("Kokoro audio was blocked; click inside Foxglove and retry."); playNextVoice(); });
  }
  function queueVoiceAudio(audio: string) {
    voiceAudioQueue.push(audio);
    if (!voicePlaying) { playNextVoice(); }
  }
  function connectVoice() {
    if (voiceSocket?.readyState === WebSocket.OPEN) { setVoiceState("Voice bridge connected; services are checked when used."); return; }
    voiceSocket?.close();
    setVoiceState("Whisper/Kokoro: connecting…");
    try {
      const socket = new WebSocket(config.voiceUrl);
      voiceSocket = socket;
      socket.onopen = () => setVoiceState("Voice bridge connected; services are checked when used.");
      socket.onerror = () => setVoiceState("Local voice bridge is unavailable; retrying…");
      socket.onclose = () => {
        if (!disposed) {
          setVoiceState("Local voice bridge is unavailable; retrying…");
          if (voiceReconnectTimer != undefined) { window.clearTimeout(voiceReconnectTimer); }
          voiceReconnectTimer = window.setTimeout(connectVoice, 3000);
        }
      };
      socket.onmessage = (event) => {
        try {
          const message = JSON.parse(String(event.data)) as Record<string, any>;
          if (message.type === "transcription") {
            const transcript = String(message.text ?? "").trim();
            if (transcript) { chatLine(`You (Whisper): ${transcript}`); sendChat(transcript, true); }
          }
          else if (message.type === "audio_chunk" && typeof message.audio === "string") { queueVoiceAudio(message.audio); setVoiceState("Kokoro is speaking…"); }
          else if (message.type === "done") {
            text("chatState", "Voice response complete"); setVoiceState("Voice bridge connected; services are ready.");
          } else if (message.type === "no_speech") { setVoiceState("Whisper heard no speech. Try again."); }
          else if (message.type === "error") { setVoiceState(String(message.message ?? "Desktop voice pipeline reported an error.")); }
        } catch (err) { setVoiceState(`Invalid voice bridge message: ${String(err)}`); }
      };
    } catch (err) { setVoiceState(`Voice connection failed: ${String(err)}`); }
  }
  function bytesToBase64(bytes: Uint8Array) {
    let binary = "";
    for (let offset=0; offset<bytes.length; offset+=32768) {
      binary += String.fromCharCode(...bytes.subarray(offset, Math.min(offset+32768, bytes.length)));
    }
    return btoa(binary);
  }
  function stopVoiceRecording() {
    if (voiceStopTimer != undefined) { window.clearTimeout(voiceStopTimer); voiceStopTimer = undefined; }
    if (voiceRecorder?.state === "recording") { voiceRecorder.stop(); }
    text("voiceRecord", "Start speaking");
  }
  async function toggleVoiceRecording() {
    if (voiceRecorder?.state === "recording") { stopVoiceRecording(); return; }
    if (voiceSocket?.readyState !== WebSocket.OPEN) { connectVoice(); setVoiceState("Connect voice first, then press Start speaking again."); return; }
    try {
      voiceStream = await navigator.mediaDevices.getUserMedia({audio: true});
      const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus") ? "audio/webm;codecs=opus" : "audio/webm";
      voiceChunks = [];
      voiceRecorder = new MediaRecorder(voiceStream, {mimeType});
      voiceRecorder.ondataavailable = (event) => { if (event.data.size) { voiceChunks.push(event.data); } };
      voiceRecorder.onstop = async () => {
        const blob = new Blob(voiceChunks, {type: mimeType});
        voiceStream?.getTracks().forEach((track) => track.stop());
        voiceStream = undefined;
        if (blob.size > 0 && blob.size <= 4_000_000 && voiceSocket?.readyState === WebSocket.OPEN) {
          const audio = bytesToBase64(new Uint8Array(await blob.arrayBuffer()));
          voiceSocket.send(JSON.stringify({type: "transcribe", audio}));
          setVoiceState("Whisper is transcribing…");
        } else { setVoiceState(blob.size > 4_000_000 ? "Recording exceeded 4 MB." : "No microphone audio captured."); }
      };
      voiceRecorder.start();
      text("voiceRecord", "Stop & send");
      setVoiceState("Recording microphone…");
      voiceStopTimer = window.setTimeout(stopVoiceRecording, 15000);
    } catch (err) { setVoiceState(`Microphone unavailable: ${String(err)}`); }
  }
  el("arm").onclick = () => { if (armed) { stop(); armed = false; } else if (fresh()) { armed = true; } refresh(); };
  el("stop").onclick = () => { stop(); armed = false; refresh(); };
  el("cameraStop").onclick = () => { panHeld = false; pan = zero(); publish("camera_cmd", pan); };
  function bindHold(button: HTMLButtonElement, camera: boolean) {
    button.onpointerdown = (event) => {
      if (!canMove() || event.button !== 0) { return; }
      event.preventDefault(); stop(); button.setPointerCapture(event.pointerId);
      const dir = camera ? button.dataset.pan : button.dataset.drive;
      if (camera) { panHeld = true; pan.angular.z = dir === "L" ? 0.3 : dir === "R" ? -0.3 : 0; pan.angular.y = dir === "U" ? -0.3 : dir === "D" ? 0.3 : 0; publish("camera_cmd", pan); }
      else { held = true; activeDriveSuffix = selectedDriveSuffix(); const v = Number(el<HTMLSelectElement>("speedSet").value); command.linear.x = dir === "F" ? v : dir === "B" ? -v : 0;
        if (config.lateral) { command.linear.y = dir === "L" ? v : dir === "R" ? -v : 0; } else { command.angular.z = dir === "L" ? 0.35 : dir === "R" ? -0.35 : 0; } publish(activeDriveSuffix, command); }
    };
    button.onpointerup = stop; button.onpointercancel = stop; button.onlostpointercapture = stop;
  }
  root.querySelectorAll<HTMLButtonElement>("[data-drive]").forEach((b) => bindHold(b, false));
  root.querySelectorAll<HTMLButtonElement>("[data-pan]").forEach((b) => bindHold(b, true));
  el("cameraOn").onclick = () => publish("camera/request", { data: JSON.stringify({ enabled: true }) });
  el("cameraOff").onclick = () => publish("camera/request", { data: JSON.stringify({ enabled: false }) });
  el("comms").onclick = () => publish("comms/request", { data: JSON.stringify({ enabled: true }) });
  el("commsOff").onclick = () => publish("comms/request", { data: JSON.stringify({ enabled: false }) });
  function sendChat(prompt: string, spoken = false) {
    if (!prompt || !canPublish() || pendingChat) { return; }
    pendingChat = `${Date.now()}-${Math.random().toString(36).slice(2)}`; chatSentAt = Date.now();
    if (spoken) { voiceRequestId = pendingChat; }
    publish("ai/request", { data: JSON.stringify({ id: pendingChat, text: prompt }) });
    if (!spoken) { chatLine(`You: ${prompt}`); }
    el<HTMLTextAreaElement>("prompt").value = ""; text("chatState", "Qwen is selecting the appropriate model…"); refresh();
  }
  el("send").onclick = () => sendChat(el<HTMLTextAreaElement>("prompt").value.trim());
  el("voiceRecord").onclick = () => { void toggleVoiceRecording(); };
  function coordinates() {
    const x=el<HTMLInputElement>("goalX").valueAsNumber, y=el<HTMLInputElement>("goalY").valueAsNumber;
    if (!Number.isFinite(x) || !Number.isFinite(y)) { text("error","Enter finite X and Y coordinates in map metres."); return; }
    return `${x}, ${y}`;
  }
  el("goXY").onclick = () => { const xy=coordinates(); if (xy) { sendChat(`${fleetMode ? el<HTMLSelectElement>("robotId").value+" " : ""}go to ${xy}`); } };
  el("saveXY").onclick = () => {
    const name=el<HTMLInputElement>("waypointName").value.trim().toLowerCase(), xy=coordinates();
    if (!/^[a-z][a-z0-9_]{0,31}$/.test(name)) { text("error","Use a waypoint name such as desk or charging_dock."); return; }
    if (xy) { sendChat(`save waypoint ${name} at ${xy}`); }
  };
  el("spin360").onclick = () => sendChat("spin 360 degrees");
  el("runTeam").onclick = () => sendChat(el<HTMLSelectElement>("teamMission").value);
  el("stopTeam").onclick = () => { publish("cmd_vel",zero()); text("chatState","Team mission cancelled; both robots stopped."); };
  el("navStop").onclick = () => { publish("cmd_vel",zero()); text("chatState","Simulation motion and remaining steps cancelled."); };
  el("apply").onclick = () => {
    const prefix = el<HTMLInputElement>("prefix").value.trim().replace(/\/$/, "");
    const voiceUrl = el<HTMLInputElement>("voiceUrl").value.trim();
    if (!/^\/[A-Za-z][A-Za-z0-9_/]*$/.test(prefix)) { text("error", "Namespace must look like /station."); return; }
    if (!/^wss?:\/\/[^/]+\/ws\/stream$/.test(voiceUrl)) { text("error", "Voice URL must use ws:// or wss:// and end in /ws/stream."); return; }
    stop(); armed = false;
    for (const suffix of ["cmd_vel", "robot_1/cmd_vel", "robot_2/cmd_vel", "camera_cmd", "comms/request", "ai/request", "camera/request"]) { context.unadvertise?.(`${config.prefix}/${suffix}`); }
    voiceSocket?.close(); voiceSocket = undefined;
    config = { prefix, lateral: el<HTMLInputElement>("lateral").checked, voiceUrl }; advertised = false; statusAt = 0;
    context.saveState(config); subscribe(); refresh();
    connectVoice();
  };
  const loseFocus = () => { if (armed || held || panHeld) { stop(); } armed = false; refresh(); };
  window.addEventListener("blur", loseFocus); document.addEventListener("visibilitychange", loseFocus);
  const timer = window.setInterval(() => { if (disposed) { return; } refresh(); if (canMove()) { if (held && activeDriveSuffix) { publish(activeDriveSuffix, command); } if (panHeld) { publish("camera_cmd", pan); } } }, 100);
  context.onRender = (state, done) => {
    try {
      if (state.didSeek) { loseFocus(); statusAt = 0; imuAt = 0; odomAt = 0; cameraAt = 0; }
      for (const event of state.currentFrame ?? []) {
        const m = event.message as Record<string, any>;
        if (event.topic === `${config.prefix}/nav/status`) {
          const nav = JSON.parse(m.data);
          fleetMode = nav.fleet === true;
          el("teamPanel").hidden = !fleetMode;
          el("fleetSelect").hidden = !fleetMode;
          el("fleetState").hidden = !fleetMode;
          if (fleetMode) {
            const robots = nav.robots as Record<string, {pose: number[]; goal?: number[]; state?: string}>;
            text("fleetState", Object.entries(robots).map(([name, robot]) => `${name}: ${robot.pose.slice(0,2).map(v => v.toFixed(2)).join(", ")} m; ${robot.state ?? (robot.goal ? "moving" : "idle")}`).join(" | ") + " · Chat: robot 2 go to 2, 3. Cancel stops both robots.");
            const mission = nav.mission;
            text("missionState", mission ? `${mission.name}: ${mission.state} · ${mission.completed_stages}/${mission.total_stages} stages completed · ${mission.stage}${mission.message ? " · "+mission.message : ""}` : "Ready. Chat: run team demo, swap places, rendezvous, or both robots return home.");
          }
        }
        if (event.topic === `${config.prefix}/status`) { status = JSON.parse(m.data) as Status; statusAt = Date.now(); }
        else if (event.topic === `${config.prefix}/nav/status`) { const nav=JSON.parse(m.data); text("navState", `SIMULATION: ${String(nav.state)} · pose ${nav.pose?.slice(0,2).map((v:number)=>v.toFixed(2)).join(", ")} m · heading ${(nav.heading_degrees ?? 0).toFixed(1)}° · ${nav.queued_steps ?? 0} queued steps${nav.turn_progress_degrees != null ? ` · turned ${nav.turn_progress_degrees.toFixed(1)}°` : ""}${nav.goal_error_metres != null ? ` · goal error ${(nav.goal_error_metres*100).toFixed(1)} cm` : ""}${nav.planned_length_metres != null ? ` · planned ${nav.planned_length_metres.toFixed(2)} m` : ""}`); text("waypoints", `Saved waypoints: ${Object.entries(nav.landmarks ?? {}).map(([name,xy])=>`${name} (${(xy as number[]).map(v=>v.toFixed(1)).join(", ")})`).join(" · ")}`); }
        else if (event.topic === "/camera/emeet/status") { const camera=JSON.parse(m.data); cameraAt=Date.now(); text("cameraState", camera.enabled === false ? "Camera: OFF · capture and inference idle" : camera.error ? `Camera: ${String(camera.error)}` : "Camera: ON · live capture and inference"); }
        else if (event.topic === "/imu/data") {
          const q = m.orientation; const n = q ? Math.hypot(q.x, q.y, q.z, q.w) : 0;
          if (n > 0.0001 && Number.isFinite(n) && m.orientation_covariance?.[0] !== -1) {
            const x=q.x/n,y=q.y/n,z=q.z/n,w=q.w/n;
            const roll=Math.atan2(2*(w*x+y*z),1-2*(x*x+y*y))*180/Math.PI;
            const pitch=Math.asin(Math.max(-1,Math.min(1,2*(w*y-z*x))))*180/Math.PI;
            const yaw=Math.atan2(2*(w*z+x*y),1-2*(y*y+z*z))*180/Math.PI;
            el("attitude").style.transform=`translateY(${pitch}px) rotate(${-roll}deg)`; el("attitude").style.opacity="1";
            text("angles", `R ${roll.toFixed(1)}° · P ${pitch.toFixed(1)}° · Y ${yaw.toFixed(1)}°`); imuAt=Date.now();
          }
        } else if (event.topic === "/odom") { const v=m.twist?.twist?.linear; if (v && Number.isFinite(v.x) && Number.isFinite(v.y)) { text("speed", Math.hypot(v.x,v.y).toFixed(2)); odomAt=Date.now(); } }
        else if (event.topic === `${config.prefix}/ai/response`) {
          const response=JSON.parse(m.data);
          if (response.execution_event === true) { chatLine(`Robot: ${String(response.text)} [${String(response.id).slice(-8)}]`); }
          else if (response.id === pendingChat && response.final === false) { text("chatState", String(response.text)); }
          else if (response.id === pendingChat) {
            const answer=String(response.text);
            chatLine(`Robot [${String(response.model ?? "AI")}]: ${answer}`);
            if (response.id === voiceRequestId) {
              if (response.ok && voiceSocket?.readyState === WebSocket.OPEN) {
                voiceSocket.send(JSON.stringify({type:"speak", text:answer.slice(0,2000)}));
                setVoiceState("Kokoro is preparing speech…");
              } else { setVoiceState("The AI reply failed, so no speech was generated."); }
              voiceRequestId=undefined;
            }
            pendingChat=undefined;
            text("chatState", response.ok ? "Response received" : "Backend not ready");
          }
        }
      }
      refresh();
    } catch (err) { text("error", `Invalid telemetry: ${String(err)}`); }
    finally { done(); }
  };
  context.watch("currentFrame"); context.watch("didSeek"); subscribe(); refresh(); connectVoice();
  return () => { disposed=true; stop(); stopVoiceRecording(); if (voiceReconnectTimer != undefined) { window.clearTimeout(voiceReconnectTimer); } voiceStream?.getTracks().forEach((track) => track.stop()); voiceSocket?.close(); window.clearInterval(timer); window.removeEventListener("blur",loseFocus); document.removeEventListener("visibilitychange",loseFocus); for(const suffix of ["cmd_vel","robot_1/cmd_vel","robot_2/cmd_vel","camera_cmd","comms/request","ai/request","camera/request"]){ context.unadvertise?.(`${config.prefix}/${suffix}`); } root.replaceChildren(); };
}
