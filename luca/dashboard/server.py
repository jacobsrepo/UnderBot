#!/usr/bin/env python3
"""L.U.C.A. Web Interface: 3D Particle Orb + Wake-Word Voice + Chat + Kinect Feed."""

import base64
import html
import json
import os
import re
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import String

WHISPER_URL = os.environ.get("WHISPER_URL", "http://100.91.10.61:8081/inference")
TTS_URL = os.environ.get("TTS_URL", "http://100.91.10.61:8082/tts")
AI_STREAM_URL = os.environ.get("AI_STREAM_URL", "http://127.0.0.1:8083/chat_stream")
AI_HISTORY_URL = os.environ.get("AI_HISTORY_URL", "http://127.0.0.1:8083/history")
AI_EVENTS_URL = os.environ.get("AI_EVENTS_URL", "http://127.0.0.1:8083/events")
AI_KIOSK_CARD_URL = os.environ.get("AI_KIOSK_CARD_URL", "http://127.0.0.1:8083/kiosk_card")
AI_KIOSK_ACTION_URL = os.environ.get("AI_KIOSK_ACTION_URL", "http://127.0.0.1:8083/kiosk_action")

_WAKE_CORE = (
    r"hey[\s,.:!?-]+"
    r"(?:luca|luka|lucca|lukas|lucas|louca|lucah|looka|loka|l\.?\s*u\.?\s*c\.?\s*a\.?)"
)
WAKE_RE = re.compile(r"\b" + _WAKE_CORE + r"\b", re.IGNORECASE)
WAKE_STRIP_RE = re.compile(r"^\s*" + _WAKE_CORE + r"[\s,.:!?-]*", re.IGNORECASE)
SLEEP_RE = re.compile(
    r"^\s*(?:go\s+to\s+sleep|sleep|stop\s+listening|that'?s\s+all|no\s*,?\s*that'?s\s+all|"
    r"now\s*,?\s*that'?s\s+about\s+it|that'?s\s+about\s+it|peace|bye(?:\s+luca)?)\s*[.!?]*\s*$",
    re.IGNORECASE,
)

ORB_JS = r"""
    const canvas = document.getElementById("luca-canvas");
    const TWO_PI = Math.PI * 2;
    const KIOSK_PERF = window.location.search.indexOf("kiosk=1") !== -1;
    let pipCanvasEl = document.getElementById("pip-canvas");
    let webViewElOrb = document.getElementById("web-view");

    const glOpts = { alpha: false, antialias: false, depth: false, stencil: false, powerPreference: "high-performance" };
    const gl = canvas.getContext("webgl2", glOpts) || canvas.getContext("webgl", glOpts);

    let hudCanvas = null;
    let ctx = null;
    if (gl) {
      hudCanvas = document.createElement("canvas");
      hudCanvas.id = "luca-hud-canvas";
      hudCanvas.style.cssText = "position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:2;";
      canvas.style.position = "relative";
      canvas.style.zIndex = "1";
      if (canvas.parentElement) canvas.parentElement.appendChild(hudCanvas);
      ctx = hudCanvas.getContext("2d");
    } else {
      ctx = canvas.getContext("2d", { alpha: false, desynchronized: true }) || canvas.getContext("2d");
    }

    const N = 484; // 22 x 22 for exact Kinect depth grid symmetry
    const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));
    const BOOT_DURATION = 2.65;

    const STATES = {
      boot:      { tint: [248, 250, 252], accent: [226, 232, 240] },
      idle_off:  { tint: [220, 68, 68],   accent: [248, 113, 113] },
      idle:      { tint: [226, 232, 240], accent: [148, 163, 184] },
      listening: { tint: [248, 250, 252], accent: [56, 189, 248] },
      thinking:  { tint: [226, 232, 240], accent: [245, 158, 11] },
      speaking:  { tint: [248, 250, 252], accent: [125, 211, 252] },
      weather:   { tint: [254, 240, 138], accent: [251, 191, 36] },
      vision:    { tint: [226, 232, 240], accent: [34, 211, 238] },
      timer:     { tint: [226, 232, 240], accent: [52, 211, 153] },
      reminder:  { tint: [245, 158, 11],  accent: [251, 191, 36] },
      transit:   { tint: [16, 185, 129],  accent: [56, 189, 248] },
      briefing:  { tint: [251, 146, 60],  accent: [56, 189, 248] },
      agenda:    { tint: [56, 189, 248],  accent: [148, 163, 184] },
      watchdog:  { tint: [244, 63, 94],   accent: [52, 211, 153] },
      lab:       { tint: [129, 140, 248], accent: [56, 189, 248] },
      qr:        { tint: [248, 250, 252], accent: [56, 189, 248] },
      radio:     { tint: [168, 85, 247],  accent: [56, 189, 248] },
      clock:     { tint: [226, 232, 240], accent: [56, 189, 248] }
    };

    const WEATHER_PALETTES = {
      clear:  { tint: [254, 240, 138], accent: [251, 191, 36] },
      cloudy: { tint: [203, 213, 225], accent: [148, 163, 184] },
      rain:   { tint: [203, 213, 225], accent: [56, 189, 248] },
      snow:   { tint: [226, 232, 240], accent: [186, 230, 253] },
      storm:  { tint: [148, 163, 184], accent: [250, 204, 21] },
      fog:    { tint: [203, 213, 225], accent: [148, 163, 184] }
    };

    function wmoToWeatherKind(code, condition) {
      const c = Number(code);
      if (!Number.isNaN(c) && code !== null && code !== undefined) {
        if (c <= 1) return "clear";
        if (c <= 3) return "cloudy";
        if (c === 45 || c === 48) return "fog";
        if ((c >= 51 && c <= 67) || (c >= 80 && c <= 82)) return "rain";
        if ((c >= 71 && c <= 77) || c === 85 || c === 86) return "snow";
        if (c >= 95) return "storm";
      }
      const cond = String(condition || "").toLowerCase();
      if (cond.includes("thunder") || cond.includes("storm")) return "storm";
      if (cond.includes("snow") || cond.includes("sleet")) return "snow";
      if (cond.includes("rain") || cond.includes("drizzle") || cond.includes("shower")) return "rain";
      if (cond.includes("fog") || cond.includes("mist") || cond.includes("haze")) return "fog";
      if (cond.includes("cloud") || cond.includes("overcast")) return "cloudy";
      return "clear";
    }

    let activeKey = "boot";
    let bootStartMs = performance.now();
    let liveSpeechEnv = 0;
    let liveMicEnv = 0;
    let telemetryData = {
      weather:  { place: "Weingarten", temp_c: null, condition: "", humidity: null, wind_kmh: null },
      vision:   { name: "No face", distance_m: null, position: null },
      timer:    { label: "Timer", duration_s: 60, _endPerfMs: 0 },
      reminder: { time: "--:--", text: "Reminder", repeat: "once" },
      transit:  { stop: "Weingarten Post", line: "Bus", destination: "Ravensburg", in_minutes: 0, delay_min: 0 },
      briefing: { temp_c: null, due_count: 0, last_seen: "NONE", greeting: "BRIEFING // DAILY" },
      agenda:   { events_count: 0, tasks_count: 0, hero: "AGENDA", sub: "0 EVENTS · 0 TASKS" },
      watchdog: { mode: "normal", armed: false, auto_light: false, idle_minutes: 15, guest_count: 0 },
      lab:      { hero: "PI OK", sub: "AMBRO_PC READY" },
      qr:       { label: "QR STASH", content: "", matrix: [] },
      radio:    { playing: false, station: "RADIO", url: "", sub: "LIVE STREAM" }
    };

    const cur = {
      tint: [...STATES.boot.tint],
      accent: [...STATES.boot.accent],
      weatherA: 0,
      visionA: 0,
      timerA: 0,
      reminderA: 0,
      transitA: 0,
      briefingA: 0,
      agendaA: 0,
      watchdogA: 0,
      labA: 0,
      qrA: 0,
      radioA: 0,
      clockA: 0
    };

    function hash(n) {
      const s = Math.sin(n * 127.1 + 311.7) * 43758.5453123;
      return s - Math.floor(s);
    }

    const points = [];
    const GRID = 22;
    for (let i = 0; i < N; i++) {
      const y = 1 - (i / (N - 1)) * 2;
      const r = Math.sqrt(Math.max(0, 1 - y * y));
      const theta = GOLDEN_ANGLE * i;
      const sx = Math.cos(theta) * r;
      const sz = Math.sin(theta) * r;

      const gx = (i % GRID) / (GRID - 1) * 2 - 1;
      const gy = Math.floor(i / GRID) / (GRID - 1) * 2 - 1;

      const ang1 = hash(i * 3 + 1) * Math.PI * 2;
      const ang2 = Math.acos(2 * hash(i * 3 + 2) - 1);
      const dist = 105 + hash(i * 3 + 3) * 85;
      const burstX = Math.sin(ang2) * Math.cos(ang1) * dist * 1.45;
      const burstY = Math.cos(ang2) * dist * 0.95;
      const burstZ = Math.sin(ang2) * Math.sin(ang1) * dist;

      const lx = (i % 8) - 3.5;
      const ly = (Math.floor(i / 8) % 8) - 3.5;
      const lz = (Math.floor(i / 64) % 8) - 3.2;

      points.push({
        sx, sy: y, sz,
        theta,
        phi: Math.acos(Math.max(-1, Math.min(1, y))),
        gx, gy,
        lx, ly, lz,
        r1: hash(i * 5 + 1), r2: hash(i * 5 + 2), r3: hash(i * 5 + 3), r4: hash(i * 5 + 4),
        hot: 0,
        ringGroup: i % 3,
        burstX, burstY, burstZ,
        x: 0, y: 0, z: 0,
        tx: 0, ty: 0, tz: 0
      });
    }

    const BUCKETS = 8;
    const bucketBufs = Array.from({ length: BUCKETS * 2 }, () => new Float32Array(N * 3));
    const bucketLen = new Int32Array(BUCKETS * 2);

    function setOrbState(key, data) {
      if (!STATES[key]) return;
      if (key === "weather" && data) {
        telemetryData.weather = Object.assign({}, telemetryData.weather, data);
      } else if (key === "vision" && data) {
        telemetryData.vision = Object.assign({}, telemetryData.vision, data);
      } else if (key === "timer" && data) {
        const dur = Math.max(1, Number(data.duration_s || 60));
        const rem = data.remaining_s != null ? Number(data.remaining_s) : dur;
        const sameId = data.id && telemetryData.timer && telemetryData.timer.id === data.id && telemetryData.timer._endPerfMs > 0;
        const nextEnd = (data._endPerfMs && data._endPerfMs > 0) ? data._endPerfMs : (sameId ? telemetryData.timer._endPerfMs : (performance.now() + rem * 1000));
        telemetryData.timer = Object.assign({}, telemetryData.timer, data, { duration_s: dur, _endPerfMs: nextEnd });
      } else if (key === "reminder" && data) {
        telemetryData.reminder = Object.assign({}, telemetryData.reminder, data);
      } else if (key === "transit" && data) {
        telemetryData.transit = Object.assign({}, telemetryData.transit, data);
      } else if (key === "briefing" && data) {
        telemetryData.briefing = Object.assign({}, telemetryData.briefing, data);
      } else if (key === "agenda" && data) {
        telemetryData.agenda = Object.assign({}, telemetryData.agenda, data);
      } else if (key === "watchdog" && data) {
        telemetryData.watchdog = Object.assign({}, telemetryData.watchdog, data);
      } else if (key === "lab" && data) {
        telemetryData.lab = Object.assign({}, telemetryData.lab, data);
      } else if (key === "qr" && data) {
        telemetryData.qr = Object.assign({}, telemetryData.qr, data);
      } else if (key === "radio" && data) {
        telemetryData.radio = Object.assign({}, telemetryData.radio, data);
      }
      if (key === "boot" && activeKey !== "boot") {
        bootStartMs = performance.now();
        for (let i = 0; i < N; i++) {
          points[i].x = 0;
          points[i].y = 0;
          points[i].z = 0;
        }
      }
      activeKey = key;
    }

    let dpr = 1, glDpr = 1, cssW = 600, cssH = 400;
    function resizeOrb() {
      const rect = canvas.getBoundingClientRect();
      dpr = KIOSK_PERF ? 1 : Math.min(window.devicePixelRatio || 1, 2);
      const glScale = dpr;
      glDpr = glScale;
      cssW = Math.max(240, rect.width || window.innerWidth);
      cssH = Math.max(240, rect.height || window.innerHeight);
      const gw = Math.round(cssW * glScale);
      const gh = Math.round(cssH * glScale);
      canvas.width = gw;
      canvas.height = gh;
      if (hudCanvas) {
        hudCanvas.width = Math.round(cssW * dpr);
        hudCanvas.height = Math.round(cssH * dpr);
      }
      if (gl) gl.viewport(0, 0, gw, gh);
    }
    window.addEventListener("resize", resizeOrb);
    resizeOrb();

    function lerp(a, b, f) { return a + (b - a) * f; }
    function clamp01(v) { return Math.max(0, Math.min(1, v)); }
    function easeOutCubic(x) { return 1 - Math.pow(1 - x, 3); }
    function easeInOutCubic(x) { return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; }

    function rotY(x, y, z, a) {
      const c = Math.cos(a), s = Math.sin(a);
      return [x * c + z * s, y, -x * s + z * c];
    }
    function rotX(x, y, z, a) {
      const c = Math.cos(a), s = Math.sin(a);
      return [x, y * c - z * s, y * s + z * c];
    }
    function rotZ(x, y, z, a) {
      const c = Math.cos(a), s = Math.sin(a);
      return [x * c - y * s, x * s + y * c, z];
    }

    let lastTs = performance.now();

    function computeTargets(t, bootElapsed, speechEnv, micEnv) {
      const sweepY = Math.sin(t * 2.4) * 58;
      const idleR = 74 + Math.sin(t * 1.4) * 1.8;
      const idleCy = Math.cos(t * 0.22), idleSy = Math.sin(t * 0.22);
      const idleCx = Math.cos(0.22), idleSx = Math.sin(0.22);
      const thkCy = Math.cos(t * 0.48), thkSy = Math.sin(t * 0.48);
      const thkAngX = 0.38 + Math.sin(t * 0.5) * 0.12;
      const thkCx = Math.cos(thkAngX), thkSx = Math.sin(thkAngX);
      const spkCy = thkCy, spkSy = thkSy;
      const spkCx = Math.cos(0.18), spkSx = Math.sin(0.18);
      const spkT1 = t * 6.5, spkT2 = t * 3.2, spkT3 = t * 4.1, spkT4 = t * 2.7;
      const spkAmp = 2.8 + speechEnv * 17.5, spkBaseR = 72 + speechEnv * 9;
      const clkCy = Math.cos(t * 0.28), clkSy = Math.sin(t * 0.28);
      const clkCx = Math.cos(0.18), clkSx = Math.sin(0.18);
      for (let i = 0; i < N; i++) {
        const p = points[i];
        let x = 0, y = 0, z = 0;
        p.hot = 0;

        if (activeKey === "boot") {
          const baseR = 74;
          const [sx, sy, sz] = rotX(...rotY(p.sx * baseR, p.sy * baseR, p.sz * baseR, t * 0.28), 0.22);

          if (bootElapsed < 0.85) {
            const u = easeOutCubic(clamp01(bootElapsed / 0.85));
            const drift = bootElapsed * 0.45;
            [x, y, z] = rotY(p.burstX * u, p.burstY * u, p.burstZ * u, drift);
          } else {
            const u = easeInOutCubic(clamp01((bootElapsed - 0.85) / 1.30));
            const swirl = (1 - u) * 1.65;
            const [bx, by, bz] = rotY(p.burstX, p.burstY, p.burstZ, 0.38 + swirl);
            x = lerp(bx, sx, u);
            y = lerp(by, sy, u);
            z = lerp(bz, sz, u);
          }
        }
        else if (activeKey === "idle" || activeKey === "idle_off") {
          const bx = p.sx * idleR, by = p.sy * idleR, bz = p.sz * idleR;
          x = bx * idleCy + bz * idleSy;
          const rz1 = -bx * idleSy + bz * idleCy;
          y = by * idleCx - rz1 * idleSx;
          z = by * idleSx + rz1 * idleCx;
        }
        else if (activeKey === "listening") {
          if (i < 340) {
            const ringIdx = i % 4;
            const frac = Math.floor(i / 4) / 85;
            const ang = frac * Math.PI * 2 + t * (ringIdx % 2 === 0 ? 0.35 : -0.25);
            const ringR = 36 + ringIdx * 13 + (ringIdx === 3 ? micEnv * 8 : micEnv * 3.5);
            x = Math.cos(ang) * ringR;
            y = Math.sin(ang) * ringR;
            z = Math.sin(ang * 4 + t * 4) * (2.5 + micEnv * 6);
          } else {
            const barIdx = i - 340;
            const cols = 12;
            const col = barIdx % cols;
            const row = Math.floor(barIdx / cols);
            const totalRows = Math.ceil((N - 340) / cols);
            const u = (col / (cols - 1)) * 2 - 1;
            const v = (row / Math.max(1, totalRows - 1)) * 2 - 1;
            const env = Math.max(0.2, Math.abs(Math.sin(t * 5.2 + col * 0.7)) * (0.45 + 0.55 * micEnv) * (1 - Math.abs(u) * 0.35));
            x = u * 23;
            y = v * 20 * env;
            z = 12;
          }
        }
        else if (activeKey === "thinking") {
          const sp = 16.5;
          let bx = p.lx * sp;
          const by = p.ly * sp;
          let bz = p.lz * sp;
          const wave = Math.exp(-Math.pow((by - sweepY) / 14, 2));
          bx *= (1 + wave * 0.14);
          bz *= (1 + wave * 0.14);
          p.hot = wave > 0.45 ? 1 : 0;
          x = bx * thkCy + bz * thkSy;
          const rz1 = -bx * thkSy + bz * thkCy;
          y = by * thkCx - rz1 * thkSx;
          z = by * thkSx + rz1 * thkCx;
        }
        else if (activeKey === "speaking") {
          const h1 = Math.sin(p.phi * 5 - spkT1) * Math.cos(p.theta * 3 + spkT2);
          const h2 = Math.sin(p.phi * 3 + spkT3) * Math.sin(p.theta * 4 - spkT4);
          const r = spkBaseR + (h1 * 0.6 + h2 * 0.4) * spkAmp;
          const bx = p.sx * r, by = p.sy * r, bz = p.sz * r;
          x = bx * spkCy + bz * spkSy;
          const rz1 = -bx * spkSy + bz * spkCy;
          y = by * spkCx - rz1 * spkSx;
          z = by * spkSx + rz1 * spkCx;
        }
        else if (activeKey === "weather") {
          const cxShift = -82;
          const wData = telemetryData.weather || {};
          const wKind = wmoToWeatherKind(wData.weather_code, wData.condition);
          if (wKind === "clear") {
            if (i < 290) {
              const r = 34 + Math.sin(t * 2.1 + p.r1 * 6) * 1.6 + speechEnv * 3.0;
              [x, y, z] = rotY(p.sx * r, p.sy * r, p.sz * r, t * 0.45);
              x += cxShift;
              p.hot = i % 3 === 0 ? 1 : 0;
            } else {
              const rayIdx = i - 290;
              const totalRays = 12;
              const ray = rayIdx % totalRays;
              const seg = Math.floor(rayIdx / totalRays) / ((N - 290) / totalRays);
              const ang = (ray / totalRays) * Math.PI * 2 + t * 0.22;
              const dist = 44 + seg * 24 + Math.sin(t * 3 + ray) * 2.5 + speechEnv * 4.0;
              x = cxShift + Math.cos(ang) * dist;
              y = Math.sin(ang) * dist;
              z = Math.sin(ang * 2 + t) * 5;
              p.hot = 1;
            }
          } else if (wKind === "cloudy") {
            const puff = i % 3;
            const ox = puff === 0 ? -24 : (puff === 1 ? 6 : 30);
            const oy = puff === 1 ? -14 : 2;
            const rad = puff === 1 ? 30 : 22;
            const [rx, ry, rz] = rotY(p.sx * rad, p.sy * rad * 0.72, p.sz * rad * 0.85, t * 0.16);
            x = cxShift + ox + rx + Math.sin(t * 0.7 + puff) * 2;
            y = oy + ry;
            z = rz;
            p.hot = p.sy < -0.2 ? 1 : 0;
          } else if (wKind === "rain") {
            if (i < 290) {
              const puff = i % 3;
              const ox = puff === 0 ? -22 : (puff === 1 ? 4 : 26);
              const oy = puff === 1 ? -34 : -22;
              const rad = puff === 1 ? 26 : 19;
              x = cxShift + ox + p.sx * rad;
              y = oy + p.sy * rad * 0.65;
              z = p.sz * rad * 0.7;
            } else {
              const dIdx = i - 290;
              const col = dIdx % 16;
              const drop = ((p.r2 + t * 1.45) % 1);
              const streakOff = (Math.floor(dIdx / 16) % 3) * 4.5;
              x = cxShift - 44 + (col / 15) * 88 - drop * 10 - streakOff * 0.15;
              y = -4 + drop * 68 + streakOff;
              z = (p.r3 - 0.5) * 24;
              p.hot = 1;
            }
          } else if (wKind === "snow") {
            if (i < 200) {
              const puff = i % 2;
              const ox = puff === 0 ? -16 : 16;
              const oy = puff === 0 ? -34 : -28;
              x = cxShift + ox + p.sx * 24;
              y = oy + p.sy * 14;
              z = p.sz * 16;
            } else {
              const fall = ((p.r1 + t * (0.32 + p.r2 * 0.18)) % 1);
              x = cxShift + (p.r3 * 2 - 1) * 58 + Math.sin(t * 2.2 + p.r4 * 12) * 8;
              y = -18 + fall * 86;
              z = (p.r4 - 0.5) * 40 + Math.cos(t * 1.8 + p.r2 * 10) * 6;
              p.hot = (i % 2 === 0) ? 1 : 0;
            }
          } else if (wKind === "storm") {
            const boltCycle = (t * 0.7) % 1;
            const boltFlash = boltCycle < 0.16 ? 1 : 0;
            if (i < 340) {
              const puff = i % 3;
              const ox = puff === 0 ? -24 : (puff === 1 ? 2 : 26);
              const oy = puff === 1 ? -32 : -20;
              const rad = puff === 1 ? 29 : 21;
              x = cxShift + ox + p.sx * rad + Math.sin(t * 5 + i) * 0.8;
              y = oy + p.sy * rad * 0.68;
              z = p.sz * rad * 0.75;
              p.hot = boltFlash && p.sy > 0.2 ? 1 : 0;
            } else {
              const k = (i - 340) / (N - 340);
              const zig = k < 0.45 ? k * 28 : (k < 0.55 ? 12 - (k - 0.45) * 240 : -12 + (k - 0.55) * 45);
              x = cxShift + zig + (p.r1 - 0.5) * 3.5;
              y = -4 + k * 64;
              z = (p.r2 - 0.5) * 6;
              p.hot = 1;
            }
          } else {
            const band = i % 6;
            const u = (Math.floor(i / 6) / (N / 6)) * 2 - 1;
            const drift = Math.sin(t * (0.8 + band * 0.15) + band * 1.3) * 14;
            x = cxShift + u * 56 + drift;
            y = (band - 2.5) * 15 + Math.sin(u * 4 + t * 1.2 + band) * 2.5;
            z = (p.r3 - 0.5) * 32;
            p.hot = band % 2 === 0 ? 1 : 0;
          }
        }
        else if (activeKey === "vision") {
          const cxShift = -82;
          const u = p.gx;
          const v = p.gy;
          const headDist = Math.hypot(u * 1.25, (v + 0.28) * 1.3);
          const torsoDist = Math.hypot(u * 0.9, (v - 0.35) * 1.1);
          const depthBump = Math.exp(-headDist * headDist * 7.5) * 34 + Math.exp(-torsoDist * torsoDist * 4.2) * 26;
          const px = u * 64;
          const py = v * 52;
          const pz = depthBump + Math.sin(u * 6 + t * 2.5) * 1.2;
          let [rx, ry, rz] = rotX(px, py, pz, -0.58);
          [rx, ry, rz] = rotY(rx, ry, rz, Math.sin(t * 0.6) * 0.24);
          x = cxShift + rx;
          y = ry + 4;
          z = rz;
        }
        else if (activeKey === "timer") {
          const cxShift = -82;
          const td = telemetryData.timer || {};
          const remS = Math.max(0, ((td._endPerfMs || 0) - performance.now()) / 1000);
          const fracRem = clamp01(remS / Math.max(1, td.duration_s || 60));
          if (i < 380) {
            const k = i / 380;
            const ring = i % 2;
            const R = ring === 0 ? 58 : 48;
            const ang = -Math.PI * 0.5 + k * Math.PI * 2;
            x = cxShift + Math.cos(ang) * R;
            y = Math.sin(ang) * R;
            z = Math.sin(ang * 3 + t * 1.5) * 4;
            p.hot = k <= fracRem ? 1 : 0;
          } else {
            const r = 18 + Math.sin(t * 4.0) * 2.5;
            [x, y, z] = rotY(p.sx * r, p.sy * r, p.sz * r, t * 0.9);
            x += cxShift;
            p.hot = 1;
          }
        }
        else if (activeKey === "reminder") {
          const cxShift = -82;
          const ring = i % 3;
          const ang = p.theta + t * (0.45 + ring * 0.22);
          const R = 28 + ring * 16 + Math.sin(t * 2.2 + ring) * 2.0;
          let [rx, ry, rz] = rotX(Math.cos(ang) * R, Math.sin(ang * 2 + ring) * 6, Math.sin(ang) * R, 0.35);
          x = cxShift + rx;
          y = ry;
          z = rz;
          p.hot = ring === 0 ? 1 : 0;
        }
        else if (activeKey === "transit") {
          const cxShift = -82;
          const lane = (i % 3) - 1;
          const speed = lane === 0 ? 0.24 : 0.16;
          const u = (((i / N) + t * speed) % 1) * 2 - 1;
          x = cxShift + u * 58;
          y = lane * 20 + Math.sin(u * 4 + t * 2.0 + lane) * 2.5;
          z = Math.cos(u * 3 + t * 1.4) * 14;
          p.hot = lane === 0 ? 1 : 0;
        }
        else if (activeKey === "briefing") {
          const cxShift = -82;
          const pulse = 50 + Math.sin(t * 2.0 + p.phi * 3) * 4.5;
          const [rx, ry, rz] = rotY(p.sx * pulse, p.sy * pulse - 4, p.sz * pulse, t * 0.25);
          x = cxShift + rx;
          y = ry;
          z = rz;
          p.hot = p.sy < -0.1 ? 1 : 0;
        }
        else if (activeKey === "agenda") {
          const cxShift = -82;
          const row = i % 3;
          const col = ((Math.floor(i / 3) / (N / 3)) * 2 - 1) * 54;
          x = cxShift + col;
          y = (row - 1) * 22;
          z = Math.sin(col * 0.06 + t * 1.8 + row) * 9;
          p.hot = row === 0 ? 1 : 0;
        }
        else if (activeKey === "watchdog") {
          const cxShift = -82;
          const ang = p.theta + t * 1.35;
          const rr = 14 + ((i % 12) / 12) * 46;
          let [rx, ry, rz] = rotX(Math.cos(ang) * rr, Math.sin(rr * 0.14 - t * 3.2) * 5, Math.sin(ang) * rr, 0.45);
          x = cxShift + rx;
          y = ry;
          z = rz;
          p.hot = (i % 6 === 0) ? 1 : 0;
        }
        else if (activeKey === "lab") {
          const cxShift = -82;
          const side = (i % 2 === 0) ? -34 : 34;
          const r = 24 + (i % 2 === 0 ? 0 : Math.sin(t * 2.5) * 2);
          const [rx, ry, rz] = rotY(p.sx * r, p.sy * r, p.sz * r, t * 0.4 * (i % 2 === 0 ? 1 : -1));
          x = cxShift + side + rx;
          y = ry;
          z = rz;
          p.hot = (i % 2 === 0) ? 0 : 1;
        }
        else if (activeKey === "radio") {
          const cxShift = -82;
          const u = (i / N) * 2 - 1;
          const amp = 22 + speechEnv * 22;
          x = cxShift + u * 62;
          y = Math.sin(u * 5.5 + t * 3.2) * amp + p.sy * 8;
          z = Math.cos(u * 4.0 + t * 2.1) * 16 + p.sz * 6;
          p.hot = (i % 4 === 0) ? 1 : 0;
        }
        else if (activeKey === "qr") {
          const cxShift = -82;
          const ang = p.theta + t * 0.3;
          x = cxShift + Math.cos(ang) * 74;
          y = Math.sin(ang) * 74;
          z = 0;
          p.hot = 0;
        }
        else if (activeKey === "clock") {
          const r = 66 + Math.sin(t * 1.3 + p.r1 * 4) * 1.6;
          const bx = p.sx * r, by = p.sy * r, bz = p.sz * r;
          const rx = bx * clkCy + bz * clkSy;
          const rz1 = -bx * clkSy + bz * clkCy;
          const ry = by * clkCx - rz1 * clkSx;
          const rz = by * clkSx + rz1 * clkCx;
          x = rx + (p.sx >= 0 ? 86 : -86);
          y = ry;
          z = rz;
          p.hot = (Math.abs(p.sx) < 0.22 || i % 7 === 0) ? 1 : 0;
        }

        p.tx = x;
        p.ty = y;
        p.tz = z;
      }
    }

    function drawTelemetryOverlay(cx, cy, sc, bootElapsed) {
      if (activeKey === "boot") {
        if (bootElapsed < 0.7) {
          const flash = Math.sin(clamp01(bootElapsed / 0.7) * Math.PI);
          const g = ctx.createRadialGradient(cx, cy, 1, cx, cy, 42 * sc);
          g.addColorStop(0, `rgba(255,255,255,${(0.9 * flash).toFixed(3)})`);
          g.addColorStop(1, "rgba(255,255,255,0)");
          ctx.fillStyle = g;
          ctx.beginPath();
          ctx.arc(cx, cy, 42 * sc, 0, Math.PI * 2);
          ctx.fill();
        }

        if (bootElapsed >= 1.85 && bootElapsed <= 2.55) {
          const p = (bootElapsed - 1.85) / 0.7;
          const r = (74 + easeOutCubic(p) * 34) * sc;
          ctx.beginPath();
          ctx.arc(cx, cy, r, 0, Math.PI * 2);
          ctx.strokeStyle = `rgba(226, 232, 240, ${(1 - p) * 0.45})`;
          ctx.lineWidth = 1.2;
          ctx.stroke();
        }

        const fadeIn = clamp01((bootElapsed - 0.15) / 0.45);
        const fadeOut = clamp01((BOOT_DURATION - bootElapsed) / 0.45);
        const textA = Math.min(fadeIn, fadeOut);
        if (textA > 0.01) {
          ctx.save();
          ctx.globalAlpha = textA;
          ctx.textAlign = "center";
          ctx.fillStyle = "#f8fafc";
          ctx.font = `500 ${Math.round(13 * Math.min(1.25, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
          ctx.fillText("L . U . C . A .", cx, cy + 108 * sc);

          const lineW = 140 * sc * easeOutCubic(clamp01((bootElapsed - 0.25) / 0.75));
          ctx.fillStyle = "rgba(148, 163, 184, 0.4)";
          ctx.fillRect(cx - lineW * 0.5, cy + 118 * sc, lineW, 1);

          ctx.fillStyle = "#64748b";
          ctx.font = `500 ${Math.round(11 * Math.min(1.2, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
          ctx.fillText("LEARNING · UNDERSTANDING · CONTROL · ACTUATION", cx, cy + 134 * sc);
          ctx.restore();
        }
      }

      if (activeKey === "idle_off") {
        ctx.beginPath();
        ctx.arc(cx, cy, 94 * sc, 0, Math.PI * 2);
        ctx.strokeStyle = "rgba(239, 68, 68, 0.24)";
        ctx.lineWidth = 1;
        ctx.stroke();
      } else if (activeKey === "idle" || activeKey === "speaking" || activeKey === "listening") {
        const ringAlpha = activeKey === "idle" ? 0.10 : 0.16;
        ctx.beginPath();
        ctx.arc(cx, cy, 94 * sc, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(148, 163, 184, ${ringAlpha})`;
        ctx.lineWidth = 1;
        ctx.stroke();
      }

      if (cur.weatherA > 0.02) {
        const w = telemetryData.weather || {};
        const tempTxt = w.temp_c != null ? `${Math.round(w.temp_c)}°C` : "--";
        const placeTxt = (w.place || "Weingarten").toUpperCase();
        const condTxt = (w.condition || "LIVE").toUpperCase();
        const rhTxt = w.humidity != null ? ` · ${w.humidity}% RH` : "";
        ctx.save();
        ctx.globalAlpha = cur.weatherA;
        ctx.textAlign = "left";
        const tx = cx + 10 * sc;
        ctx.fillStyle = "#64748b";
        ctx.font = `500 ${Math.round(12 * Math.min(1.25, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText("OPEN-METEO // LIVE", tx, cy - 34 * sc);

        ctx.fillStyle = "#f8fafc";
        ctx.font = `500 ${Math.round(40 * Math.min(1.3, sc))}px -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif`;
        ctx.fillText(tempTxt, tx, cy + 8 * sc);

        ctx.fillStyle = "#94a3b8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.2, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(`${placeTxt} · ${condTxt}${rhTxt}`, tx, cy + 38 * sc);
        ctx.restore();
      }

      if (cur.visionA > 0.02) {
        const v = telemetryData.vision || {};
        const distTxt = v.distance_m != null ? `${Number(v.distance_m).toFixed(2)} m` : "LIVE";
        const nameTxt = (v.name || "NO FACE").toUpperCase();
        const posTxt = v.position ? ` · ${String(v.position).toUpperCase()}` : "";
        ctx.save();
        ctx.globalAlpha = cur.visionA;
        ctx.textAlign = "left";
        const tx = cx + 10 * sc;
        ctx.fillStyle = "#22d3ee";
        ctx.font = `500 ${Math.round(12 * Math.min(1.25, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText("KINECT V2 // DEPTH LOCK", tx, cy - 34 * sc);

        ctx.fillStyle = "#f8fafc";
        ctx.font = `500 ${Math.round(36 * Math.min(1.3, sc))}px -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif`;
        ctx.fillText(distTxt, tx, cy + 6 * sc);

        ctx.fillStyle = "#94a3b8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.2, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(`${nameTxt}${posTxt}`, tx, cy + 36 * sc);
        ctx.restore();
      }

      if (cur.timerA > 0.02) {
        const td = telemetryData.timer || {};
        const remSec = Math.max(0, Math.ceil(((td._endPerfMs || 0) - performance.now()) / 1000));
        const mins = Math.floor(remSec / 60);
        const secs = remSec % 60;
        const clockTxt = `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
        const lblTxt = String(td.label || "TIMER").toUpperCase();
        ctx.save();
        ctx.globalAlpha = cur.timerA;
        ctx.textAlign = "left";
        const tx = cx + 10 * sc;
        ctx.fillStyle = remSec <= 10 ? "#f59e0b" : "#34d399";
        ctx.font = `500 ${Math.round(12 * Math.min(1.25, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(remSec === 0 ? "TIMER // COMPLETE" : "TIMER // ACTIVE", tx, cy - 34 * sc);

        ctx.fillStyle = "#f8fafc";
        ctx.font = `500 ${Math.round(40 * Math.min(1.3, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(clockTxt, tx, cy + 8 * sc);

        ctx.fillStyle = "#94a3b8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.2, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(lblTxt, tx, cy + 38 * sc);
        ctx.restore();
      }

      if (cur.reminderA > 0.02) {
        const rd = telemetryData.reminder || {};
        const tmTxt = String(rd.time || "--:--");
        const repTxt = String(rd.repeat || "once").toUpperCase();
        const subTxt = `${String(rd.text || "Reminder").toUpperCase().slice(0, 32)} · ${repTxt}`;
        ctx.save();
        ctx.globalAlpha = cur.reminderA;
        ctx.textAlign = "left";
        const tx = cx + 10 * sc;
        ctx.fillStyle = "#f59e0b";
        ctx.font = `500 ${Math.round(12 * Math.min(1.25, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(`REMINDER // ${repTxt}`, tx, cy - 34 * sc);

        ctx.fillStyle = "#f8fafc";
        ctx.font = `500 ${Math.round(40 * Math.min(1.3, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(tmTxt, tx, cy + 8 * sc);

        ctx.fillStyle = "#94a3b8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.2, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(subTxt, tx, cy + 38 * sc);
        ctx.restore();
      }

      if (cur.transitA > 0.02) {
        const tr = telemetryData.transit || {};
        const stopTxt = String(tr.stop || "WEINGARTEN POST").toUpperCase().slice(0, 26);
        const mins = Number(tr.in_minutes || 0);
        const etaTxt = mins <= 0 ? "NOW" : `IN ${mins} MIN`;
        const delayTxt = Number(tr.delay_min || 0) > 0 ? `+${tr.delay_min}M` : "ON TIME";
        const destShort = String(tr.destination || "").split(",").pop().trim().toUpperCase().slice(0, 18);
        const subTxt = `${String(tr.line || "").toUpperCase()} -> ${destShort} · ${delayTxt}`;
        ctx.save();
        ctx.globalAlpha = cur.transitA;
        ctx.textAlign = "left";
        const tx = cx + 10 * sc;
        ctx.fillStyle = "#34d399";
        ctx.font = `500 ${Math.round(12 * Math.min(1.25, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(`BODO // ${stopTxt}`, tx, cy - 34 * sc);

        ctx.fillStyle = "#f8fafc";
        ctx.font = `500 ${Math.round(38 * Math.min(1.3, sc))}px -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif`;
        ctx.fillText(etaTxt, tx, cy + 8 * sc);

        ctx.fillStyle = "#94a3b8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.2, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(subTxt, tx, cy + 38 * sc);
        ctx.restore();
      }

      if (cur.briefingA > 0.02) {
        const bf = telemetryData.briefing || {};
        const eyeTxt = String(bf.greeting || "BRIEFING // DAILY").toUpperCase();
        const tStr = bf.temp_c != null ? `${Math.round(bf.temp_c)}°C · ` : "";
        const heroTxt = `${tStr}${Number(bf.due_count || 0)} DUE`;
        const subTxt = `LAST SEEN: ${String(bf.last_seen || "NONE").toUpperCase()}`;
        ctx.save();
        ctx.globalAlpha = cur.briefingA;
        ctx.textAlign = "left";
        const tx = cx + 10 * sc;
        ctx.fillStyle = "#fb923c";
        ctx.font = `500 ${Math.round(12 * Math.min(1.25, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(eyeTxt, tx, cy - 34 * sc);

        ctx.fillStyle = "#f8fafc";
        ctx.font = `500 ${Math.round(36 * Math.min(1.3, sc))}px -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif`;
        ctx.fillText(heroTxt, tx, cy + 8 * sc);

        ctx.fillStyle = "#94a3b8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.2, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(subTxt, tx, cy + 38 * sc);
        ctx.restore();
      }

      if (cur.agendaA > 0.02) {
        const ag = telemetryData.agenda || {};
        const evCnt = Number(ag.events_count || 0);
        const tkCnt = Number(ag.tasks_count || 0);
        const eyeTxt = `AGENDA // ${evCnt} EVENTS · ${tkCnt} TASKS`;
        const heroTxt = String(ag.hero || "AGENDA").toUpperCase().slice(0, 18);
        const subTxt = String(ag.sub || "OPEN ITEMS").toUpperCase().slice(0, 34);
        ctx.save();
        ctx.globalAlpha = cur.agendaA;
        ctx.textAlign = "left";
        const tx = cx + 10 * sc;
        ctx.fillStyle = "#38bdf8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.25, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(eyeTxt, tx, cy - 34 * sc);

        ctx.fillStyle = "#f8fafc";
        ctx.font = `500 ${Math.round(32 * Math.min(1.3, sc))}px -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif`;
        ctx.fillText(heroTxt, tx, cy + 8 * sc);

        ctx.fillStyle = "#94a3b8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.2, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(subTxt, tx, cy + 38 * sc);
        ctx.restore();
      }

      if (cur.watchdogA > 0.02) {
        const wd = telemetryData.watchdog || {};
        const armed = Boolean(wd.armed);
        const eyeTxt = armed ? "WATCHDOG // ARMED" : `SMART ROOM // ${String(wd.mode || "NORMAL").toUpperCase()}`;
        const heroTxt = armed ? "AWAY" : "ACTIVE";
        const autoTxt = wd.auto_light ? `AUTO-LIGHT ${Number(wd.idle_minutes || 15)}M` : "AUTO-LIGHT OFF";
        const subTxt = `${autoTxt} · ${Number(wd.guest_count || 0)} MEMOS`;
        ctx.save();
        ctx.globalAlpha = cur.watchdogA;
        ctx.textAlign = "left";
        const tx = cx + 10 * sc;
        ctx.fillStyle = armed ? "#f43f5e" : "#34d399";
        ctx.font = `500 ${Math.round(12 * Math.min(1.25, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(eyeTxt, tx, cy - 34 * sc);

        ctx.fillStyle = "#f8fafc";
        ctx.font = `500 ${Math.round(38 * Math.min(1.3, sc))}px -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif`;
        ctx.fillText(heroTxt, tx, cy + 8 * sc);

        ctx.fillStyle = "#94a3b8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.2, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(subTxt, tx, cy + 38 * sc);
        ctx.restore();
      }

      if (cur.labA > 0.02) {
        const lb = telemetryData.lab || {};
        ctx.save();
        ctx.globalAlpha = cur.labA;
        ctx.textAlign = "left";
        const tx = cx + 10 * sc;
        ctx.fillStyle = "#818cf8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.25, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText("LAB // PI 5 + AMBRO_PC", tx, cy - 34 * sc);

        ctx.fillStyle = "#f8fafc";
        ctx.font = `500 ${Math.round(34 * Math.min(1.3, sc))}px -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif`;
        ctx.fillText(String(lb.hero || "PI OK").toUpperCase().slice(0, 20), tx, cy + 8 * sc);

        ctx.fillStyle = "#94a3b8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.2, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(String(lb.sub || "TELEMETRY").toUpperCase().slice(0, 34), tx, cy + 38 * sc);
        ctx.restore();
      }

      if (cur.radioA > 0.02) {
        const rd = telemetryData.radio || {};
        ctx.save();
        ctx.globalAlpha = cur.radioA;
        ctx.textAlign = "left";
        const tx = cx + 10 * sc;
        ctx.fillStyle = "#c084fc";
        ctx.font = `500 ${Math.round(12 * Math.min(1.25, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(rd.playing ? "RADIO // LIVE STREAM" : "STREAM // READY", tx, cy - 34 * sc);

        ctx.fillStyle = "#f8fafc";
        ctx.font = `500 ${Math.round(38 * Math.min(1.3, sc))}px -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif`;
        ctx.fillText(String(rd.station || "RADIO").toUpperCase().slice(0, 14), tx, cy + 8 * sc);

        ctx.fillStyle = "#94a3b8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.2, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(String(rd.sub || "LIVE").toUpperCase().slice(0, 34), tx, cy + 38 * sc);
        ctx.restore();
      }

      if (cur.qrA > 0.02) {
        const qd = telemetryData.qr || {};
        const mat = Array.isArray(qd.matrix) ? qd.matrix : [];
        ctx.save();
        ctx.globalAlpha = cur.qrA;
        if (mat.length > 0) {
          const rows = mat.length;
          const cell = Math.max(2.6, Math.min(5.0, (124 * sc) / rows));
          const sz = rows * cell;
          const ox = (cx - 82 * sc) - sz * 0.5;
          const oy = cy - sz * 0.5;
          ctx.fillStyle = "#f8fafc";
          ctx.beginPath();
          for (let r = 0; r < rows; r++) {
            const line = mat[r] || "";
            for (let c = 0; c < line.length; c++) {
              if (line[c] === "1") {
                const qx = ox + c * cell + cell * 0.5;
                const qy = oy + r * cell + cell * 0.5;
                const qrad = cell * 0.4;
                ctx.moveTo(qx + qrad, qy);
                ctx.arc(qx, qy, qrad, 0, TWO_PI);
              }
            }
          }
          ctx.fill();
        }
        ctx.textAlign = "left";
        const tx = cx + 10 * sc;
        ctx.fillStyle = "#38bdf8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.25, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText("QR STASH // SCAN TO OPEN", tx, cy - 34 * sc);

        ctx.fillStyle = "#f8fafc";
        ctx.font = `500 ${Math.round(30 * Math.min(1.3, sc))}px -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif`;
        ctx.fillText(String(qd.label || "LINK").toUpperCase().slice(0, 18), tx, cy + 8 * sc);

        ctx.fillStyle = "#94a3b8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.2, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(String(qd.content || "").replace(/^https?:\/\//i, "").slice(0, 32), tx, cy + 38 * sc);
        ctx.restore();
      }

      if (cur.clockA > 0.02) {
        const nowD = new Date();
        const hhmm = `${String(nowD.getHours()).padStart(2, "0")}:${String(nowD.getMinutes()).padStart(2, "0")}`;
        const dateTxt = nowD.toLocaleDateString("en-US", { weekday: "short", day: "2-digit", month: "short" }).toUpperCase();
        const secProg = (nowD.getSeconds() + nowD.getMilliseconds() / 1000) / 60;
        const w = telemetryData.weather || {};
        const subTxt = (w.temp_c != null)
          ? `${String(w.place || "WEINGARTEN").toUpperCase()} · ${Math.round(w.temp_c)}°C`
          : "SAY HEY LUCA";
        ctx.save();
        ctx.globalAlpha = cur.clockA;
        ctx.textAlign = "center";
        ctx.fillStyle = "#38bdf8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.25, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(`TIME // ${dateTxt}`, cx, cy - 40 * sc);

        ctx.fillStyle = "#f8fafc";
        ctx.font = `400 ${Math.round(54 * Math.min(1.3, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(hhmm, cx, cy + 16 * sc);

        const barW = 108 * sc;
        ctx.fillStyle = "rgba(148, 163, 184, 0.18)";
        ctx.fillRect(cx - barW * 0.5, cy + 30 * sc, barW, 1.5 * sc);
        ctx.fillStyle = "#38bdf8";
        ctx.fillRect(cx - barW * 0.5, cy + 30 * sc, barW * secProg, 1.5 * sc);

        ctx.fillStyle = "#94a3b8";
        ctx.font = `500 ${Math.round(12 * Math.min(1.2, sc))}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillText(subTxt, cx, cy + 54 * sc);
        ctx.restore();
      }
    }

    let hudWasDrawn = false;
    let lastHudDrawMs = 0;
    let touchYaw = 0, touchPitch = 0;
    let touchVelYaw = 0, touchVelPitch = 0;
    let touchDragging = false;
    let touchNdcX = 0, touchNdcY = 0, touchStrength = 0;
    let rippleStartMs = 0, rippleColor = [56/255, 189/255, 248/255];

    window.lucaTouchImpulse = (dyaw, dpitch) => {
      touchDragging = true;
      touchYaw = Math.max(-0.95, Math.min(0.95, touchYaw + dyaw));
      touchPitch = Math.max(-0.65, Math.min(0.65, touchPitch + dpitch));
      touchVelYaw = dyaw * 0.75;
      touchVelPitch = dpitch * 0.75;
    };

    window.lucaTouchPoint = (clientX, clientY, active) => {
      touchDragging = Boolean(active);
      if (active) {
        const rect = canvas.getBoundingClientRect();
        touchNdcX = ((clientX - rect.left) / Math.max(1, rect.width)) * 2 - 1;
        touchNdcY = 1 - ((clientY - rect.top) / Math.max(1, rect.height)) * 2;
        touchStrength = 1.0;
      }
    };

    window.lucaTriggerRipple = (rgbTriple) => {
      rippleStartMs = performance.now();
      if (Array.isArray(rgbTriple) && rgbTriple.length === 3) {
        rippleColor = [rgbTriple[0] / 255, rgbTriple[1] / 255, rgbTriple[2] / 255];
      } else {
        rippleColor = [56 / 255, 189 / 255, 248 / 255];
      }
    };

    let glPts = null, glRing = null;
    if (gl) {
      function compileShader(type, src) {
        const sh = gl.createShader(type);
        gl.shaderSource(sh, src);
        gl.compileShader(sh);
        return sh;
      }
      function linkProg(vsSrc, fsSrc) {
        const p = gl.createProgram();
        gl.attachShader(p, compileShader(gl.VERTEX_SHADER, vsSrc));
        gl.attachShader(p, compileShader(gl.FRAGMENT_SHADER, fsSrc));
        gl.linkProgram(p);
        return p;
      }

      const ptsVS = `
        attribute vec4 aPosHot;
        uniform vec2 uRes;
        uniform float uScale;
        uniform float uDpr;
        uniform vec3 uTint;
        uniform vec3 uAccent;
        uniform vec2 uTouchRot;
        uniform vec3 uTouchPt;
        varying vec3 vColor;
        varying float vAlpha;
        void main() {
          float cy = cos(uTouchRot.x), sy = sin(uTouchRot.x);
          float rx = aPosHot.x * cy + aPosHot.z * sy;
          float rz1 = -aPosHot.x * sy + aPosHot.z * cy;
          float cp = cos(uTouchRot.y), sp = sin(uTouchRot.y);
          float ry = aPosHot.y * cp - rz1 * sp;
          float rz = aPosHot.y * sp + rz1 * cp;

          float px = rx * uScale;
          float py = ry * uScale;
          float pz = rz * uScale;
          float focal = 340.0 * uScale;
          float depth = focal / max(80.0 * uScale, focal - pz);
          vec2 ndc = vec2((px * depth) / (uRes.x * 0.5), -(py * depth) / (uRes.y * 0.5));

          float fingerGlow = 0.0;
          if (uTouchPt.z > 0.01) {
            float aspect = uRes.x / max(1.0, uRes.y);
            vec2 dVec = vec2((ndc.x - uTouchPt.x) * aspect, ndc.y - uTouchPt.y);
            float dist = length(dVec);
            if (dist < 0.28) {
              fingerGlow = (1.0 - dist / 0.28) * uTouchPt.z;
              ndc += normalize(dVec + vec2(0.0001)) * (fingerGlow * 0.038);
            }
          }

          gl_Position = vec4(ndc, 0.0, 1.0);
          float zNorm = clamp((rz + 90.0) / 180.0, 0.0, 1.0);
          gl_PointSize = ((0.9 + 1.25 * zNorm) * min(1.25, depth) * max(0.9, uScale * 0.92) * 2.0 + fingerGlow * 1.4) * uDpr;
          vec3 baseCol = mix(uTint, uAccent, aPosHot.w);
          vColor = mix(baseCol, vec3(0.22, 0.74, 0.97), fingerGlow * 0.65);
          vAlpha = clamp(0.16 + 0.78 * zNorm + fingerGlow * 0.25, 0.0, 1.0);
        }
      `;
      const ptsFS = `
        precision mediump float;
        varying vec3 vColor;
        varying float vAlpha;
        void main() {
          vec2 p = gl_PointCoord - vec2(0.5);
          float d = length(p);
          if (d > 0.5) discard;
          float edge = smoothstep(0.5, 0.22, d);
          gl_FragColor = vec4(vColor, vAlpha * edge);
        }
      `;
      const pProg = linkProg(ptsVS, ptsFS);
      const vboData = new Float32Array(N * 4);
      const pVbo = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, pVbo);
      gl.bufferData(gl.ARRAY_BUFFER, vboData.byteLength, gl.DYNAMIC_DRAW);
      glPts = {
        prog: pProg,
        vbo: pVbo,
        data: vboData,
        aPosHot: gl.getAttribLocation(pProg, "aPosHot"),
        uRes: gl.getUniformLocation(pProg, "uRes"),
        uScale: gl.getUniformLocation(pProg, "uScale"),
        uDpr: gl.getUniformLocation(pProg, "uDpr"),
        uTint: gl.getUniformLocation(pProg, "uTint"),
        uAccent: gl.getUniformLocation(pProg, "uAccent"),
        uTouchRot: gl.getUniformLocation(pProg, "uTouchRot"),
        uTouchPt: gl.getUniformLocation(pProg, "uTouchPt"),
      };

      const ringVS = `
        attribute vec2 aDir;
        uniform vec2 uRes;
        uniform float uRadPx;
        void main() {
          vec2 pos = aDir * uRadPx;
          gl_Position = vec4(pos.x / (uRes.x * 0.5), -pos.y / (uRes.y * 0.5), 0.0, 1.0);
        }
      `;
      const ringFS = `
        precision mediump float;
        uniform vec4 uRingCol;
        void main() {
          gl_FragColor = uRingCol;
        }
      `;
      const rProg = linkProg(ringVS, ringFS);
      const RING_SEGS = 72;
      const rVerts = new Float32Array(RING_SEGS * 2);
      for (let k = 0; k < RING_SEGS; k++) {
        const ang = (k / RING_SEGS) * TWO_PI;
        rVerts[k * 2] = Math.cos(ang);
        rVerts[k * 2 + 1] = Math.sin(ang);
      }
      const rVbo = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, rVbo);
      gl.bufferData(gl.ARRAY_BUFFER, rVerts, gl.STATIC_DRAW);
      glRing = {
        prog: rProg,
        vbo: rVbo,
        segs: RING_SEGS,
        aDir: gl.getAttribLocation(rProg, "aDir"),
        uRes: gl.getUniformLocation(rProg, "uRes"),
        uRadPx: gl.getUniformLocation(rProg, "uRadPx"),
        uRingCol: gl.getUniformLocation(rProg, "uRingCol"),
      };

      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.clearColor(2 / 255, 3 / 255, 5 / 255, 1.0);
    }

    let lastDrawMs = 0;

    function frame(nowMs) {
      const hudTransitioning = activeKey === "boot"
        || (cur.clockA > 0.015 && cur.clockA < 0.985)
        || (cur.weatherA > 0.015 && cur.weatherA < 0.985)
        || (cur.visionA > 0.015 && cur.visionA < 0.985)
        || (cur.timerA > 0.015 && cur.timerA < 0.985)
        || (cur.reminderA > 0.015 && cur.reminderA < 0.985)
        || (cur.transitA > 0.015 && cur.transitA < 0.985)
        || (cur.briefingA > 0.015 && cur.briefingA < 0.985)
        || (cur.agendaA > 0.015 && cur.agendaA < 0.985)
        || (cur.watchdogA > 0.015 && cur.watchdogA < 0.985)
        || (cur.labA > 0.015 && cur.labA < 0.985)
        || (cur.qrA > 0.015 && cur.qrA < 0.985)
        || (cur.radioA > 0.015 && cur.radioA < 0.985);
      const activeMotion = hudTransitioning
        || (rippleStartMs > 0 && (nowMs - rippleStartMs) < 500)
        || activeKey === "boot" || activeKey === "listening" || activeKey === "thinking" || activeKey === "speaking"
        || liveSpeechEnv > 0.02 || liveMicEnv > 0.02;
      if (KIOSK_PERF && !activeMotion && (nowMs - lastDrawMs) < 32) {
        requestAnimationFrame(frame);
        return;
      }
      lastDrawMs = nowMs;
      const dt = Math.min(0.05, (nowMs - lastTs) / 1000);
      lastTs = nowMs;
      const t = nowMs / 1000;
      const bootElapsed = (nowMs - bootStartMs) / 1000;

      if (activeKey === "boot" && bootElapsed >= BOOT_DURATION) {
        setOrbState("idle_off");
        if (typeof window.onBootComplete === "function") window.onBootComplete();
      }

      if (typeof window.sampleAudioEnvelope === "function") {
        const env = window.sampleAudioEnvelope();
        liveSpeechEnv = lerp(liveSpeechEnv, env.speech, 0.35);
        liveMicEnv = lerp(liveMicEnv, env.mic, 0.35);
      }

      if (!touchDragging) {
        touchYaw = Math.max(-0.95, Math.min(0.95, (touchYaw + touchVelYaw) * Math.exp(-2.8 * dt)));
        touchPitch = Math.max(-0.65, Math.min(0.65, (touchPitch + touchVelPitch) * Math.exp(-3.2 * dt)));
        touchVelYaw *= 0.88;
        touchVelPitch *= 0.88;
        touchStrength *= Math.exp(-7.5 * dt);
      }

      const spring = activeKey === "boot" ? (1 - Math.exp(-13.0 * dt)) : (1 - Math.exp(-8.5 * dt));

      let st = STATES[activeKey];
      if (activeKey === "weather") {
        const wData = telemetryData.weather || {};
        st = WEATHER_PALETTES[wmoToWeatherKind(wData.weather_code, wData.condition)] || st;
      }
      for (let i = 0; i < 3; i++) {
        cur.tint[i] = lerp(cur.tint[i], st.tint[i], spring);
        cur.accent[i] = lerp(cur.accent[i], st.accent[i], spring);
      }
      cur.weatherA  = lerp(cur.weatherA,  activeKey === "weather"  ? 1 : 0, spring);
      cur.visionA   = lerp(cur.visionA,   activeKey === "vision"   ? 1 : 0, spring);
      cur.timerA    = lerp(cur.timerA,    activeKey === "timer"    ? 1 : 0, spring);
      cur.reminderA = lerp(cur.reminderA, activeKey === "reminder" ? 1 : 0, spring);
      cur.transitA  = lerp(cur.transitA,  activeKey === "transit"  ? 1 : 0, spring);
      cur.briefingA = lerp(cur.briefingA, activeKey === "briefing" ? 1 : 0, spring);
      cur.agendaA   = lerp(cur.agendaA,   activeKey === "agenda"   ? 1 : 0, spring);
      cur.watchdogA = lerp(cur.watchdogA, activeKey === "watchdog" ? 1 : 0, spring);
      cur.labA      = lerp(cur.labA,      activeKey === "lab"      ? 1 : 0, spring);
      cur.qrA       = lerp(cur.qrA,       activeKey === "qr"       ? 1 : 0, spring);
      cur.radioA    = lerp(cur.radioA,    activeKey === "radio"    ? 1 : 0, spring);
      cur.clockA    = lerp(cur.clockA,    activeKey === "clock"    ? 1 : 0, spring);

      computeTargets(t, bootElapsed, liveSpeechEnv, liveMicEnv);

      for (let i = 0; i < N; i++) {
        const p = points[i];
        p.x = lerp(p.x, p.tx, spring);
        p.y = lerp(p.y, p.ty, spring);
        p.z = lerp(p.z, p.tz, spring);
      }

      if (!webViewElOrb) webViewElOrb = document.getElementById("web-view");
      if (!pipCanvasEl) pipCanvasEl = document.getElementById("pip-canvas");
      const webOpen = Boolean(webViewElOrb && webViewElOrb.classList.contains("open"));

      if (!webOpen && canvas.style.display !== "none") {
        const cx = cssW * 0.5;
        const cy = cssH * 0.5;
        const sc = Math.max(0.85, Math.min(1.65, Math.min(cssW / 440, cssH / 320)));
        const hotByKey = (activeKey === "thinking" || activeKey === "weather" || activeKey === "timer" || activeKey === "clock");

        if (gl && glPts && glRing) {
          gl.clear(gl.COLOR_BUFFER_BIT);

          const vboData = glPts.data;
          for (let i = 0; i < N; i++) {
            const p = points[i];
            const b = i * 4;
            vboData[b] = p.x;
            vboData[b + 1] = p.y;
            vboData[b + 2] = p.z;
            vboData[b + 3] = (hotByKey ? (p.hot ? 1.0 : 0.0) : ((i % 5 === 0) ? 1.0 : 0.0));
          }

          gl.useProgram(glPts.prog);
          gl.bindBuffer(gl.ARRAY_BUFFER, glPts.vbo);
          gl.bufferSubData(gl.ARRAY_BUFFER, 0, vboData);
          gl.enableVertexAttribArray(glPts.aPosHot);
          gl.vertexAttribPointer(glPts.aPosHot, 4, gl.FLOAT, false, 0, 0);
          gl.uniform2f(glPts.uRes, cssW, cssH);
          gl.uniform1f(glPts.uScale, sc);
          gl.uniform1f(glPts.uDpr, glDpr);
          gl.uniform3f(glPts.uTint, cur.tint[0] / 255, cur.tint[1] / 255, cur.tint[2] / 255);
          gl.uniform3f(glPts.uAccent, cur.accent[0] / 255, cur.accent[1] / 255, cur.accent[2] / 255);
          gl.uniform2f(glPts.uTouchRot, touchYaw, touchPitch);
          gl.uniform3f(glPts.uTouchPt, touchNdcX, touchNdcY, touchStrength);
          gl.drawArrays(gl.POINTS, 0, N);

          const ringActive = activeKey === "idle_off" || activeKey === "idle" || activeKey === "speaking" || activeKey === "listening";
          const ripEl = rippleStartMs > 0 ? (nowMs - rippleStartMs) / 450 : 2.0;
          if (ringActive || ripEl < 1.0) {
            gl.useProgram(glRing.prog);
            gl.bindBuffer(gl.ARRAY_BUFFER, glRing.vbo);
            gl.enableVertexAttribArray(glRing.aDir);
            gl.vertexAttribPointer(glRing.aDir, 2, gl.FLOAT, false, 0, 0);
            gl.uniform2f(glRing.uRes, cssW, cssH);
            if (ringActive) {
              gl.uniform1f(glRing.uRadPx, 94.0 * sc);
              if (activeKey === "idle_off") {
                gl.uniform4f(glRing.uRingCol, 239 / 255, 68 / 255, 68 / 255, 0.24);
              } else {
                const ringA = activeKey === "idle" ? 0.10 : 0.16;
                gl.uniform4f(glRing.uRingCol, 148 / 255, 163 / 255, 184 / 255, ringA);
              }
              gl.drawArrays(gl.LINE_LOOP, 0, glRing.segs);
            }
            if (ripEl >= 0.0 && ripEl < 1.0) {
              const u = easeOutCubic(ripEl);
              gl.uniform1f(glRing.uRadPx, (76.0 + u * 82.0) * sc);
              gl.uniform4f(glRing.uRingCol, rippleColor[0], rippleColor[1], rippleColor[2], (1.0 - u) * 0.55);
              gl.drawArrays(gl.LINE_LOOP, 0, glRing.segs);
            }
          }

          const needsHud = activeKey === "boot" || cur.clockA > 0.015 || cur.weatherA > 0.015 || cur.visionA > 0.015
            || cur.timerA > 0.015 || cur.reminderA > 0.015 || cur.transitA > 0.015 || cur.briefingA > 0.015
            || cur.agendaA > 0.015 || cur.watchdogA > 0.015 || cur.labA > 0.015 || cur.qrA > 0.015 || cur.radioA > 0.015;
          if (ctx) {
            if (!needsHud) {
              if (hudWasDrawn) {
                ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
                ctx.clearRect(0, 0, cssW, cssH);
                hudWasDrawn = false;
              }
            } else if (!hudWasDrawn || (nowMs - lastHudDrawMs) >= (hudTransitioning ? 50 : 500)) {
              ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
              ctx.clearRect(0, 0, cssW, cssH);
              drawTelemetryOverlay(cx, cy, sc, bootElapsed);
              hudWasDrawn = true;
              lastHudDrawMs = nowMs;
            }
          }
        } else if (ctx) {
          ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
          ctx.fillStyle = "#020305";
          ctx.fillRect(0, 0, cssW, cssH);

          const focal = 340 * sc;
          const radScale = Math.max(0.9, sc * 0.92);
          bucketLen.fill(0);
          for (let i = 0; i < N; i++) {
            const p = points[i];
            const px = p.x * sc;
            const py = p.y * sc;
            const pz = p.z * sc;
            const depth = focal / Math.max(80 * sc, focal - pz);
            const sx = cx + px * depth;
            const sy = cy + py * depth;
            const zNorm = Math.max(0, Math.min(1, (p.z + 90) / 180));
            const rad = (0.9 + 1.25 * zNorm) * Math.min(1.25, depth) * radScale;
            const b = Math.min(BUCKETS - 1, Math.max(0, (zNorm * BUCKETS) | 0));
            const useAccent = hotByKey ? Boolean(p.hot) : (i % 5 === 0);
            const slot = useAccent ? (b + BUCKETS) : b;
            const pos = bucketLen[slot];
            const buf = bucketBufs[slot];
            buf[pos] = sx;
            buf[pos + 1] = sy;
            buf[pos + 2] = rad;
            bucketLen[slot] = pos + 3;
          }

          const tR = Math.round(cur.tint[0]), tG = Math.round(cur.tint[1]), tB = Math.round(cur.tint[2]);
          const aR = Math.round(cur.accent[0]), aG = Math.round(cur.accent[1]), aB = Math.round(cur.accent[2]);
          for (let b = 0; b < BUCKETS; b++) {
            const a = (0.16 + 0.78 * ((b + 0.5) / BUCKETS)).toFixed(3);
            const tLen = bucketLen[b];
            if (tLen > 0) {
              const buf = bucketBufs[b];
              ctx.beginPath();
              for (let j = 0; j < tLen; j += 3) {
                const bx = buf[j], by = buf[j + 1], br = buf[j + 2];
                ctx.moveTo(bx + br, by);
                ctx.arc(bx, by, br, 0, TWO_PI);
              }
              ctx.fillStyle = `rgba(${tR},${tG},${tB},${a})`;
              ctx.fill();
            }
            const aLen = bucketLen[b + BUCKETS];
            if (aLen > 0) {
              const buf = bucketBufs[b + BUCKETS];
              ctx.beginPath();
              for (let j = 0; j < aLen; j += 3) {
                const bx = buf[j], by = buf[j + 1], br = buf[j + 2];
                ctx.moveTo(bx + br, by);
                ctx.arc(bx, by, br, 0, TWO_PI);
              }
              ctx.fillStyle = `rgba(${aR},${aG},${aB},${a})`;
              ctx.fill();
            }
          }
          drawTelemetryOverlay(cx, cy, sc, bootElapsed);
        }
      } else if (hudWasDrawn && ctx) {
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, cssW, cssH);
        hudWasDrawn = false;
      }

      if (pipCanvasEl && webOpen) {
        const pCtx = pipCanvasEl.getContext("2d");
        const w = 64, h = 64, pDpr = KIOSK_PERF ? 1 : Math.min(window.devicePixelRatio || 1, 2);
        if (pipCanvasEl.width !== w * pDpr) { pipCanvasEl.width = w * pDpr; pipCanvasEl.height = h * pDpr; }
        pCtx.setTransform(pDpr, 0, 0, pDpr, 0, 0);
        pCtx.clearRect(0, 0, w, h);
        const pCy = Math.cos(t * 0.6), pSy = Math.sin(t * 0.6);
        const tR = Math.round(cur.tint[0]), tG = Math.round(cur.tint[1]), tB = Math.round(cur.tint[2]);
        const aR = Math.round(cur.accent[0]), aG = Math.round(cur.accent[1]), aB = Math.round(cur.accent[2]);
        pCtx.beginPath();
        for (let i = 0; i < N; i += 4) {
          if (i % 5 === 0) continue;
          const p = points[i];
          const px = p.sx * 19, pz = p.sz * 19;
          const rx = px * pCy + pz * pSy, rz = -px * pSy + pz * pCy;
          const pd = 140 / (140 - rz);
          const qx = 32 + rx * pd, qy = 32 + p.sy * 19 * pd;
          const qr = 0.7 + 0.85 * Math.max(0, Math.min(1, (rz + 19) / 38));
          pCtx.moveTo(qx + qr, qy);
          pCtx.arc(qx, qy, qr, 0, TWO_PI);
        }
        pCtx.fillStyle = `rgba(${tR},${tG},${tB},0.72)`;
        pCtx.fill();
        pCtx.beginPath();
        for (let i = 0; i < N; i += 4) {
          if (i % 5 !== 0) continue;
          const p = points[i];
          const px = p.sx * 19, pz = p.sz * 19;
          const rx = px * pCy + pz * pSy, rz = -px * pSy + pz * pCy;
          const pd = 140 / (140 - rz);
          const qx = 32 + rx * pd, qy = 32 + p.sy * 19 * pd;
          const qr = 0.7 + 0.85 * Math.max(0, Math.min(1, (rz + 19) / 38));
          pCtx.moveTo(qx + qr, qy);
          pCtx.arc(qx, qy, qr, 0, TWO_PI);
        }
        pCtx.fillStyle = `rgba(${aR},${aG},${aB},0.85)`;
        pCtx.fill();
      }
      requestAnimationFrame(frame);
    }

    requestAnimationFrame(frame);
"""

VOICE_ENGINE_JS = r"""
    const dot = document.getElementById("dot");
    const statusText = document.getElementById("status-text");
    const messagesEl = document.getElementById("messages");
    const form = document.getElementById("chat-form");
    const input = document.getElementById("chat-input");
    const sendBtn = document.getElementById("send-btn");
    const liveBtn = document.getElementById("live-btn");
    const voiceSelect = document.getElementById("voice-select");
    const camBtn = document.getElementById("cam-btn");
    const camPwrBtn = document.getElementById("cam-pwr-btn");
    const kinectFeed = document.getElementById("kinect-feed");

    function getSelectedVoice() {
      if (voiceSelect) return voiceSelect.value;
      return localStorage.getItem("luca_voice") || "af_heart";
    }

    if (voiceSelect) {
      const savedVoice = localStorage.getItem("luca_voice");
      if (savedVoice && [...voiceSelect.options].some(o => o.value === savedVoice)) {
        voiceSelect.value = savedVoice;
      }
      voiceSelect.addEventListener("change", () => {
        localStorage.setItem("luca_voice", voiceSelect.value);
        if (voiceSelect.value === "off") {
          for (const src of activeSources) {
            try { src.stop(); } catch (_) {}
          }
          activeSources = [];
          pendingAudioCount = 0;
          playChain = Promise.resolve();
          syncOrbVisualState();
        }
      });
    }

    let camOn = false;
    if (camBtn && kinectFeed) {
      camBtn.addEventListener("click", () => {
        camOn = !camOn;
        camBtn.classList.toggle("active", camOn);
        if (camOn) {
          closeWebOverlay();
          canvas.style.display = "none";
          kinectFeed.src = "/stream.mjpg";
          kinectFeed.style.display = "block";
        } else {
          kinectFeed.style.display = "none";
          kinectFeed.removeAttribute("src");
          canvas.style.display = "block";
          resizeOrb();
        }
      });
    }

    const webViewEl = document.getElementById("web-view");
    const webFrameEl = document.getElementById("web-frame");
    const pipHostEl = document.getElementById("pip-host");
    const pipExtEl = document.getElementById("pip-ext");
    const pipOrbBtn = document.getElementById("pip-orb");
    const pipCloseBtn = document.getElementById("pip-close-btn");
    const pipBackBtn = document.getElementById("pip-back");
    const pipFwdBtn = document.getElementById("pip-fwd");
    let currentWebUrl = "";
    let lastWebSeq = 0;
    let webHistory = [];
    let webHistIdx = -1;

    function syncNavButtons() {
      if (pipBackBtn) pipBackBtn.disabled = webHistIdx <= 0;
      if (pipFwdBtn) pipFwdBtn.disabled = webHistIdx < 0 || webHistIdx >= webHistory.length - 1;
    }

    function openWebOverlay(url, fromHistory, opts) {
      if (!webViewEl || !webFrameEl || !url) return;
      if (camOn && camBtn) {
        camOn = false;
        camBtn.classList.remove("active");
        kinectFeed.style.display = "none";
        kinectFeed.removeAttribute("src");
        canvas.style.display = "block";
      }
      if (!fromHistory && url !== currentWebUrl) {
        webHistory = webHistory.slice(0, webHistIdx + 1);
        webHistory.push(url);
        webHistIdx = webHistory.length - 1;
      }
      currentWebUrl = url;
      const ytEmbedMatch = url.match(/^https:\/\/(?:www\.)?youtube(?:-nocookie)?\.com\/embed\/([A-Za-z0-9_-]{11})/i);
      try {
        if (pipHostEl) {
          pipHostEl.textContent = (ytEmbedMatch && opts && opts.title)
            ? String(opts.title).slice(0, 38)
            : new URL(url).hostname;
        }
      } catch (_) {
        if (pipHostEl) pipHostEl.textContent = url.slice(0, 32);
      }
      if (pipExtEl) {
        pipExtEl.href = ytEmbedMatch
          ? "https://www.youtube.com/watch?v=" + ytEmbedMatch[1]
          : url;
      }
      const isDirect = !!(opts && opts.direct)
        || /^https:\/\/(?:www\.)?openstreetmap\.org\/export\/embed\.html/i.test(url)
        || /^https:\/\/(?:www\.)?youtube(?:-nocookie)?\.com\/embed\//i.test(url);
      if (isDirect) {
        webFrameEl.src = url;
      } else {
        const hintTitle = (opts && opts.title) ? "&title=" + encodeURIComponent(opts.title) : "";
        webFrameEl.src = "/api/web_proxy?url=" + encodeURIComponent(url) + hintTitle;
      }
      webViewEl.classList.add("open");
      syncNavButtons();
    }

    function webGoBack() {
      if (webHistIdx <= 0) return;
      webHistIdx--;
      openWebOverlay(webHistory[webHistIdx], true);
    }

    function webGoForward() {
      if (webHistIdx >= webHistory.length - 1) return;
      webHistIdx++;
      openWebOverlay(webHistory[webHistIdx], true);
    }

    function handleWebNav(data) {
      if (!data) return;
      const act = data.action;
      if (act === "back") { webGoBack(); return; }
      if (act === "forward") { webGoForward(); return; }
      if (webFrameEl && webFrameEl.contentWindow && webViewEl && webViewEl.classList.contains("open")) {
        webFrameEl.contentWindow.postMessage(
          { type: "luca_web_cmd", action: act, target: data.target || "" },
          "*"
        );
      }
    }

    function closeWebOverlay() {
      if (!webViewEl || !webViewEl.classList.contains("open")) return;
      webViewEl.classList.remove("open");
      currentWebUrl = "";
      if (webFrameEl) webFrameEl.src = "about:blank";
      resizeOrb();
    }

    window.addEventListener("message", (ev) => {
      if (!ev || !ev.data || ev.data.type !== "luca_web_loaded") return;
      const loadedUrl = ev.data.url;
      if (!loadedUrl || !webViewEl || !webViewEl.classList.contains("open")) return;
      if (loadedUrl !== currentWebUrl) {
        if (webHistIdx < 0 || webHistory[webHistIdx] !== loadedUrl) {
          webHistory = webHistory.slice(0, webHistIdx + 1);
          webHistory.push(loadedUrl);
          webHistIdx = webHistory.length - 1;
        }
        currentWebUrl = loadedUrl;
        try {
          if (pipHostEl) pipHostEl.textContent = new URL(loadedUrl).hostname;
        } catch (_) {}
        if (pipExtEl) pipExtEl.href = loadedUrl;
        syncNavButtons();
      }
    });

    if (pipOrbBtn) pipOrbBtn.addEventListener("click", closeWebOverlay);
    if (pipCloseBtn) pipCloseBtn.addEventListener("click", closeWebOverlay);
    if (pipBackBtn) pipBackBtn.addEventListener("click", webGoBack);
    if (pipFwdBtn) pipFwdBtn.addEventListener("click", webGoForward);
    syncNavButtons();

    const IS_KIOSK = !HAS_CHAT_UI && new URLSearchParams(window.location.search).get("kiosk") === "1";
    if (IS_KIOSK) document.body.classList.add("kiosk-mode");
    const kioskCaptionEl = document.getElementById("kiosk-caption");
    const kioskDotsEl = document.getElementById("kiosk-dots");
    const kioskPillEl = document.getElementById("kiosk-pill");
    const kioskDimmerEl = document.getElementById("kiosk-dimmer");
    const kpMicBtn = document.getElementById("kp-mic");
    const kpMicLabelEl = document.getElementById("kp-mic-label");
    const kpMicDotEl = document.getElementById("kp-mic-dot");
    const kpCamBtn = document.getElementById("kp-cam");
    const kpCamLabelEl = document.getElementById("kp-cam-label");
    const kpCamDotEl = document.getElementById("kp-cam-dot");
    let cameraActive = true;
    const kpLightBtn = document.getElementById("kp-light");
    const kpFocusBtn = document.getElementById("kp-focus");
    const kpNightBtn = document.getElementById("kp-night");
    const kpDimBtn = document.getElementById("kp-dim");
    const kpResetBtn = document.getElementById("kp-reset");
    const kpReloadBtn = document.getElementById("kp-reload");
    let kioskMuted = false;
    let kioskCaptionTimer = null;
    let kioskPillTimer = null;
    let kioskDotsTimer = null;
    let kioskCardRevertTimer = null;
    let kioskCardIdx = 0;
    let kioskSwipeSeq = 0;
    let ambientPauseUntilMs = 0;
    let ambientStep = 0;
    let ambientWeatherData = null;
    let ambientWeatherTs = 0;
    const KIOSK_CARDS = ["orb", "clock", "weather", "lab", "transit", "agenda", "watchdog"];

    async function refreshAmbientWeather() {
      if (!IS_KIOSK) return;
      try {
        const res = await fetch("/api/kiosk_card?kind=weather", { cache: "no-store" });
        const d = await res.json();
        if (d && d.ok && d.data) {
          ambientWeatherData = d.data;
          ambientWeatherTs = performance.now();
          telemetryData.weather = Object.assign({}, telemetryData.weather, d.data);
        }
      } catch (_) {}
    }

    function syncKioskAmbient(advance = false) {
      if (!IS_KIOSK || !bootFinished) return;
      const nowMs = performance.now();
      if (!ambientWeatherData || (nowMs - ambientWeatherTs) > 300000) {
        refreshAmbientWeather();
      }
      const busyNow = Boolean(uiElemHold) || Boolean(currentWebUrl) || Boolean(currentAbort)
        || pendingAudioCount > 0 || activeSources.length > 0 || isAwakeNow()
        || Boolean(kioskDimmerEl && kioskDimmerEl.classList.contains("active"))
        || Boolean(kioskPillEl && kioskPillEl.classList.contains("open"))
        || nowMs < ambientPauseUntilMs;
      if (busyNow) return;
      ambientStep = 0;
      setOrbState("clock", {});
    }

    function showKioskDots(idx) {
      if (!IS_KIOSK || !kioskDotsEl) return;
      const dots = kioskDotsEl.querySelectorAll(".k-dot");
      for (let i = 0; i < dots.length; i++) {
        dots[i].classList.toggle("active", i === idx);
      }
      kioskDotsEl.classList.add("show");
      if (kioskDotsTimer) clearTimeout(kioskDotsTimer);
      kioskDotsTimer = setTimeout(() => {
        kioskDotsEl.classList.remove("show");
        kioskDotsTimer = null;
      }, 3000);
    }

    function syncCameraUi(active) {
      cameraActive = Boolean(active);
      if (kpCamDotEl && kpCamLabelEl) {
        kpCamDotEl.classList.remove("live", "muted");
        kpCamDotEl.classList.add(cameraActive ? "live" : "muted");
        kpCamLabelEl.textContent = cameraActive ? "Cam On" : "Cam Off";
      }
      if (camPwrBtn) {
        camPwrBtn.textContent = cameraActive ? "Stop Cam" : "Start Cam";
        camPwrBtn.classList.toggle("active", !cameraActive);
      }
      if (!cameraActive && camOn && camBtn && kinectFeed) {
        camOn = false;
        camBtn.classList.remove("active");
        kinectFeed.style.display = "none";
        kinectFeed.removeAttribute("src");
        canvas.style.display = "block";
        resizeOrb();
      }
    }

    async function refreshCameraStatus() {
      try {
        const res = await fetch("/api/state", { cache: "no-store" });
        if (!res.ok) return;
        const s = await res.json();
        if (typeof s.camera_active === "boolean") {
          syncCameraUi(s.camera_active);
        }
      } catch (_) {}
    }

    if (camPwrBtn) {
      camPwrBtn.addEventListener("click", async () => {
        camPwrBtn.disabled = true;
        try {
          const res = await fetch("/api/kiosk_action", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ action: "toggle_camera" })
          });
          const d = await res.json();
          if (d && typeof d.camera_active === "boolean") {
            syncCameraUi(d.camera_active);
          } else {
            await refreshCameraStatus();
          }
        } catch (_) {}
        camPwrBtn.disabled = false;
        pollState();
      });
    }

    async function runKioskAction(payload) {
      try {
        const res = await fetch("/api/kiosk_action", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        const d = await res.json();
        if (d && typeof d.camera_active === "boolean") {
          syncCameraUi(d.camera_active);
        }
        showKioskCaption((d && (d.message || d.error)) || "Done", { ms: 3200 });
      } catch (_) {
        showKioskCaption("Action failed", { ms: 3200 });
      }
    }

    async function showKioskCard(idx) {
      const seq = ++kioskSwipeSeq;
      kioskCardIdx = ((idx % KIOSK_CARDS.length) + KIOSK_CARDS.length) % KIOSK_CARDS.length;
      const kind = KIOSK_CARDS[kioskCardIdx];
      showKioskDots(kioskCardIdx);
      if (kioskCardRevertTimer) {
        clearTimeout(kioskCardRevertTimer);
        kioskCardRevertTimer = null;
      }
      if (uiElemTimer) {
        clearTimeout(uiElemTimer);
        uiElemTimer = null;
      }
      if (kind === "orb") {
        uiElemHold = null;
        ambientPauseUntilMs = performance.now() + 12000;
        syncOrbVisualState();
        return;
      }
      if (kind === "clock") {
        uiElemHold = { element: "clock", data: {} };
        setOrbState("clock", {});
        kioskCardRevertTimer = setTimeout(() => {
          if (kioskSwipeSeq !== seq) return;
          uiElemHold = null;
          kioskCardIdx = 0;
          ambientStep = 0;
          ambientPauseUntilMs = 0;
          syncKioskAmbient(false);
        }, 15000);
        return;
      }
      try {
        const res = await fetch("/api/kiosk_card?kind=" + encodeURIComponent(kind), { cache: "no-store" });
        if (kioskSwipeSeq !== seq) return;
        const d = await res.json();
        if (kioskSwipeSeq !== seq) return;
        if (d && d.ok && d.element) {
          if (d.element === "weather") {
            ambientWeatherData = d.data || {};
            ambientWeatherTs = performance.now();
          }
          uiElemHold = { element: d.element, data: d.data || {} };
          if (uiElemTimer) {
            clearTimeout(uiElemTimer);
            uiElemTimer = null;
          }
          setOrbState(d.element, d.data || {});
          kioskCardRevertTimer = setTimeout(() => {
            if (kioskSwipeSeq !== seq) return;
            uiElemHold = null;
            kioskCardIdx = 0;
            ambientStep = 0;
            ambientPauseUntilMs = 0;
            syncKioskAmbient(false);
          }, 15000);
        } else {
          showKioskCaption((d && d.error) || (kind + " unavailable"), { ms: 3000 });
        }
      } catch (_) {
        if (kioskSwipeSeq === seq) {
          showKioskCaption("Failed loading " + kind, { ms: 3000 });
        }
      }
    }

    function showKioskCaption(text, opts = {}) {
      if (!IS_KIOSK || !kioskCaptionEl) return;
      const clean = String(text || "").trim();
      if (!clean) return;
      kioskCaptionEl.textContent = clean;
      kioskCaptionEl.classList.toggle("user-echo", Boolean(opts.isUser));
      kioskCaptionEl.classList.add("show");
      if (kioskCaptionTimer) clearTimeout(kioskCaptionTimer);
      kioskCaptionTimer = setTimeout(() => {
        kioskCaptionEl.classList.remove("show");
        kioskCaptionTimer = null;
      }, opts.ms || 7500);
    }

    function syncKioskPillUi() {
      if (!IS_KIOSK || !kpMicDotEl || !kpMicLabelEl) return;
      kpMicDotEl.classList.remove("live", "wait", "muted");
      if (kioskMuted) {
        kpMicDotEl.classList.add("muted");
        kpMicLabelEl.textContent = "Muted";
      } else if (liveOn) {
        kpMicDotEl.classList.add("live");
        kpMicLabelEl.textContent = "Mic Live";
      } else {
        kpMicDotEl.classList.add("wait");
        kpMicLabelEl.textContent = "No Mic";
      }
    }

    function closeKioskPill() {
      if (kioskPillTimer) {
        clearTimeout(kioskPillTimer);
        kioskPillTimer = null;
      }
      if (kioskPillEl) kioskPillEl.classList.remove("open");
    }

    function openKioskPill() {
      if (!IS_KIOSK || !kioskPillEl) return;
      syncKioskPillUi();
      syncCameraUi(cameraActive);
      refreshCameraStatus();
      kioskPillEl.classList.add("open");
      if (kioskPillTimer) clearTimeout(kioskPillTimer);
      kioskPillTimer = setTimeout(closeKioskPill, 6000);
    }

    let liveOn = false;
    let voicePhase = "";
    let lastStateObj = null;
    let mediaStream = null;
    let audioCtx = null;
    let analyserNode = null;
    let analyserBuf = null;
    let micSource = null;
    let processor = null;
    let zeroGain = null;

    let preRoll = [];
    let speechChunks = [];
    let speechSamples = 0;
    let capturing = false;
    let captureStartMs = 0;
    let silenceStartMs = 0;
    let bargeFrames = 0;
    let startFrames = 0;
    let cooldownUntilMs = 0;
    let noiseFloor = 0.006;

    let currentAbort = null;
    let activeSources = [];
    let nextPlayTime = 0;
    let pendingAudioCount = 0;
    let playChain = Promise.resolve();
    let turnGen = 0;

    let bootFinished = false;
    let rawMicRms = 0;
    let uiElemHold = null;
    let uiElemTimer = null;

    let awakeUntilMs = 0;
    let checkingWakeOnly = false;
    let sleepAfterTurn = false;

    function isAwakeNow() {
      return liveOn && performance.now() < awakeUntilMs;
    }

    function syncOrbVisualState() {
      if (!bootFinished && activeKey === "boot") return;
      if (uiElemHold) {
        setOrbState(uiElemHold.element, uiElemHold.data);
        return;
      }
      if (pendingAudioCount > 0 || activeSources.length > 0) {
        setOrbState("speaking");
        return;
      }
      if (currentAbort && !checkingWakeOnly) {
        setOrbState("thinking");
        return;
      }
      if (liveOn && isAwakeNow()) {
        setOrbState("listening");
        return;
      }
      if (IS_KIOSK && bootFinished && performance.now() >= ambientPauseUntilMs) {
        setOrbState("clock", {});
        return;
      }
      if (liveOn) {
        setOrbState("idle");
        return;
      }
      setOrbState("idle_off");
    }

    window.onBootComplete = () => {
      bootFinished = true;
      syncOrbVisualState();
      if (IS_KIOSK) {
        ambientStep = 0;
        syncKioskAmbient(false);
      }
    };

    function scheduleUiRevert() {
      if (uiElemHold && uiElemHold.element === "timer") return;
      if (uiElemTimer) clearTimeout(uiElemTimer);
      uiElemTimer = setTimeout(() => {
        uiElemHold = null;
        uiElemTimer = null;
        syncOrbVisualState();
      }, 6000);
    }

    window.sampleAudioEnvelope = () => {
      let speech = 0;
      if (analyserNode && analyserBuf && activeSources.length > 0) {
        analyserNode.getByteTimeDomainData(analyserBuf);
        let sumSq = 0;
        for (let i = 0; i < analyserBuf.length; i++) {
          const v = (analyserBuf[i] - 128) / 128.0;
          sumSq += v * v;
        }
        speech = Math.min(1, Math.sqrt(sumSq / analyserBuf.length) * 4.8);
      }
      const mic = (liveOn && isAwakeNow()) ? Math.min(1, rawMicRms * 15.0) : 0;
      rawMicRms *= 0.88;
      return { speech, mic };
    };

    function appendMsg(cls, text) {
      if (!messagesEl) return null;
      const div = document.createElement("div");
      div.className = "msg " + cls;
      div.textContent = text;
      messagesEl.appendChild(div);
      messagesEl.scrollTop = messagesEl.scrollHeight;
      return div;
    }

    async function ensureAudioCtx() {
      if (!audioCtx) {
        audioCtx = new (window.AudioContext || window.webkitAudioContext)();
        analyserNode = audioCtx.createAnalyser();
        analyserNode.fftSize = 256;
        analyserNode.connect(audioCtx.destination);
        analyserBuf = new Uint8Array(analyserNode.fftSize);
        nextPlayTime = audioCtx.currentTime;
      }
      if (audioCtx.state === "suspended") {
        await audioCtx.resume();
      }
      return audioCtx;
    }

    function updateStatusDisplay(stateObj) {
      if (stateObj) {
        lastStateObj = stateObj;
        if (typeof stateObj.camera_active === "boolean") {
          syncCameraUi(stateObj.camera_active);
        }
      }
      if (dot && statusText) {
        if (liveOn) {
          dot.classList.remove("live");
          dot.classList.add("voice");
          if (pendingAudioCount > 0 || activeSources.length > 0) {
            statusText.textContent = "Speaking";
          } else if (currentAbort && !checkingWakeOnly) {
            statusText.textContent = "Thinking";
          } else if (isAwakeNow()) {
            statusText.textContent = voicePhase || "Listening";
          } else {
            statusText.textContent = "Standby (Say Hey Luca)";
          }
          syncOrbVisualState();
          return;
        }
        dot.classList.remove("voice");
        const s = lastStateObj;
        if (!s) {
          syncOrbVisualState();
          return;
        }
        const fresh = Boolean(s.fresh);
        dot.classList.toggle("live", fresh);
        const people = Array.isArray(s.people_detected) ? s.people_detected : [];
        if (!fresh) {
          statusText.textContent = "Offline";
        } else if (people.length > 0) {
          const labels = people.map(p => p.distance_m != null ? `${p.name} (${p.distance_m.toFixed(2)}m)` : p.name);
          statusText.textContent = labels.join(", ");
        } else {
          statusText.textContent = "Online";
        }
      }
      syncOrbVisualState();
    }

    async function pollState() {
      if (!HAS_CHAT_UI && liveOn) return;
      try {
        const res = await fetch("/api/state", { cache: "no-store" });
        if (!res.ok) throw new Error("HTTP " + res.status);
        const s = await res.json();
        if (typeof s.camera_active === "boolean") {
          syncCameraUi(s.camera_active);
        }
        if (!HAS_CHAT_UI && !liveOn) {
          if (s.ui_state === "web" && s.ui_data && s.ui_data.url) {
            const seq = s.web_seq || 0;
            if (seq !== lastWebSeq) {
              lastWebSeq = seq;
              openWebOverlay(s.ui_data.url, false, s.ui_data);
            }
          } else {
            if (currentWebUrl && s.ui_state !== "web") closeWebOverlay();
            if (uiElemHold) return;
            if (s.ui_state && s.ui_state !== "idle" && STATES[s.ui_state]) {
              setOrbState(s.ui_state, s.ui_data || null);
            } else if (IS_KIOSK && bootFinished && performance.now() >= ambientPauseUntilMs) {
              setOrbState("clock", {});
            } else if (bootFinished) {
              setOrbState("idle_off");
            }
          }
          return;
        }
        updateStatusDisplay(s);
      } catch (_) {
        if (dot && statusText && !liveOn) {
          dot.classList.remove("live");
          statusText.textContent = "Offline";
        }
      }
    }

    const radioAudio = new Audio();
    radioAudio.preload = "none";

    function applyRadioUi(data) {
      if (!data) return;
      if (data.playing && data.url) {
        if (radioAudio.src !== data.url) radioAudio.src = data.url;
        radioAudio.play().catch(() => {});
      } else if (data.playing === false && data.station === "STOPPED") {
        radioAudio.pause();
        radioAudio.removeAttribute("src");
      }
    }

    function stopAudioOnly() {
      try { radioAudio.pause(); } catch (_) {}
      if (uiElemTimer) {
        clearTimeout(uiElemTimer);
        uiElemTimer = null;
      }
      uiElemHold = null;
      for (const src of activeSources) {
        try { src.stop(); } catch (_) {}
      }
      activeSources = [];
      pendingAudioCount = 0;
      playChain = Promise.resolve();
      if (audioCtx) {
        nextPlayTime = audioCtx.currentTime;
      }
    }

    function stopPlaybackAndStream() {
      turnGen++;
      checkingWakeOnly = false;
      sleepAfterTurn = false;
      stopAudioOnly();
      if (currentAbort) {
        currentAbort.abort();
        currentAbort = null;
      }
      syncOrbVisualState();
    }

    function queueAudioBase64(b64, expectedGen) {
      if (getSelectedVoice() === "off" || expectedGen !== turnGen) return;
      pendingAudioCount++;
      if (liveOn) {
        voicePhase = "Speaking";
        updateStatusDisplay(null);
      } else {
        syncOrbVisualState();
      }

      playChain = playChain.then(async () => {
        try {
          if (getSelectedVoice() === "off" || expectedGen !== turnGen) {
            return;
          }
          const ctx = await ensureAudioCtx();
          if (expectedGen !== turnGen) return;

          const bin = atob(b64);
          const bytes = new Uint8Array(bin.length);
          for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
          const decoded = await ctx.decodeAudioData(bytes.buffer.slice(0));
          if (expectedGen !== turnGen || getSelectedVoice() === "off") return;

          const src = ctx.createBufferSource();
          src.buffer = decoded;
          src.connect(analyserNode || ctx.destination);
          const now = ctx.currentTime;
          const startAt = Math.max(now + 0.02, nextPlayTime);
          nextPlayTime = startAt + decoded.duration;
          activeSources.push(src);
          syncOrbVisualState();

          src.onended = () => {
            activeSources = activeSources.filter(s => s !== src);
            pendingAudioCount = Math.max(0, pendingAudioCount - 1);
            if (pendingAudioCount === 0 && activeSources.length === 0) {
              cooldownUntilMs = Math.max(cooldownUntilMs, performance.now() + 650);
              if (sleepAfterTurn) {
                sleepAfterTurn = false;
                awakeUntilMs = 0;
                ambientStep = 0;
                ambientPauseUntilMs = performance.now() + 1500;
              } else if (liveOn && awakeUntilMs > 0) {
                awakeUntilMs = performance.now() + 12000;
              }
              if (!currentAbort && liveOn) {
                voicePhase = isAwakeNow() ? "Listening" : "";
              }
              if (uiElemHold && !currentAbort) {
                scheduleUiRevert();
              }
              updateStatusDisplay(null);
            }
          };
          src.start(startAt);
        } catch (err) {
          pendingAudioCount = Math.max(0, pendingAudioCount - 1);
          if (expectedGen === turnGen) {
            appendMsg("err", "Audio playback error: " + (err && err.message ? err.message : String(err)));
            if (pendingAudioCount === 0 && !currentAbort && liveOn) {
              voicePhase = isAwakeNow() ? "Listening" : "";
            }
            updateStatusDisplay(null);
          }
        }
      });
    }

    async function consumeNdjsonStream(res, myGen, existingBotEl) {
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let lineBuf = "";
      let userEl = null;
      let botEl = existingBotEl || null;
      let botText = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        lineBuf += decoder.decode(value, { stream: true });
        const lines = lineBuf.split("\n");
        lineBuf = lines.pop() || "";

        for (const line of lines) {
          const trimmed = line.trim();
          if (!trimmed) continue;
          let ev;
          try { ev = JSON.parse(trimmed); } catch (_) { continue; }

          if (ev.type === "empty" || ev.type === "ignored") {
            checkingWakeOnly = false;
            return { empty: true };
          }
          if (ev.type === "awake") {
            checkingWakeOnly = false;
            sleepAfterTurn = false;
            uiElemHold = null;
            kioskCardIdx = 0;
            if (kioskCardRevertTimer) {
              clearTimeout(kioskCardRevertTimer);
              kioskCardRevertTimer = null;
            }
            stopAudioOnly();
            awakeUntilMs = performance.now() + 12000;
            syncOrbVisualState();
          } else if (ev.type === "sleep") {
            sleepAfterTurn = true;
          } else if (ev.type === "ui_element" && ev.element === "web" && ev.data && ev.data.url) {
            checkingWakeOnly = false;
            openWebOverlay(ev.data.url, false, ev.data);
          } else if (ev.type === "ui_element" && ev.element === "web_nav") {
            checkingWakeOnly = false;
            handleWebNav(ev.data || {});
          } else if (ev.type === "ui_element" && ev.element === "orb") {
            checkingWakeOnly = false;
            uiElemHold = null;
            closeWebOverlay();
            syncOrbVisualState();
          } else if (ev.type === "ui_element" && (ev.element === "weather" || ev.element === "vision" || ev.element === "timer" || ev.element === "reminder" || ev.element === "transit" || ev.element === "briefing" || ev.element === "agenda" || ev.element === "watchdog" || ev.element === "lab" || ev.element === "qr" || ev.element === "radio")) {
            checkingWakeOnly = false;
            closeWebOverlay();
            if (ev.element === "radio") applyRadioUi(ev.data || {});
            uiElemHold = { element: ev.element, data: ev.data || {} };
            if (uiElemTimer) {
              clearTimeout(uiElemTimer);
              uiElemTimer = null;
            }
            setOrbState(ev.element, ev.data || {});
          } else if (ev.type === "transcript") {
            checkingWakeOnly = false;
            userEl = appendMsg("user", ev.text);
            if (!HAS_CHAT_UI && ev.text) showKioskCaption(ev.text, { isUser: true, ms: 4000 });
            if (HAS_CHAT_UI && !botEl) botEl = appendMsg("bot", "");
            syncOrbVisualState();
          } else if (ev.type === "delta") {
            checkingWakeOnly = false;
            botText += ev.text;
            if (HAS_CHAT_UI) {
              if (!botEl) botEl = appendMsg("bot", "");
              botEl.textContent = botText;
              messagesEl.scrollTop = messagesEl.scrollHeight;
            } else {
              showKioskCaption(botText, { ms: 8000 });
            }
          } else if (ev.type === "audio" && ev.wav_b64) {
            checkingWakeOnly = false;
            queueAudioBase64(ev.wav_b64, myGen);
          } else if (ev.type === "error") {
            checkingWakeOnly = false;
            if (HAS_CHAT_UI) {
              if (!botEl) botEl = appendMsg("err", ev.error || "Request failed");
              else {
                botEl.className = "msg err";
                botEl.textContent = ev.error || "Request failed";
              }
            } else {
              showKioskCaption(ev.error || "Request failed", { ms: 4500 });
            }
          }
        }
      }
      return { empty: false };
    }

    if (form) {
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const text = input.value.trim();
        if (!text || sendBtn.disabled) return;
        input.value = "";

        const voice = getSelectedVoice();
        const speak = voice !== "off";
        if (speak) {
          try { await ensureAudioCtx(); } catch (_) {}
        }

        stopPlaybackAndStream();
        const myGen = turnGen;
        const ac = new AbortController();
        currentAbort = ac;
        checkingWakeOnly = false;
        syncOrbVisualState();

        appendMsg("user", text);
        const botEl = appendMsg("bot", "Thinking...");
        sendBtn.disabled = true;

        try {
          const res = await fetch("/api/chat_stream", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text, speak, voice }),
            signal: ac.signal
          });
          if (!res.ok || !res.body) throw new Error("HTTP " + res.status);
          await consumeNdjsonStream(res, myGen, botEl);
        } catch (err) {
          if (!err || err.name !== "AbortError") {
            botEl.className = "msg err";
            botEl.textContent = "Connection error";
          }
        } finally {
          if (currentAbort === ac) currentAbort = null;
          if (uiElemHold && pendingAudioCount === 0 && activeSources.length === 0) {
            scheduleUiRevert();
          }
          sendBtn.disabled = false;
          syncOrbVisualState();
          input.focus();
        }
      });
    }

    function downsampleTo16k(floatBuf, inRate) {
      if (inRate === 16000) {
        const out = new Int16Array(floatBuf.length);
        for (let i = 0; i < floatBuf.length; i++) {
          const s = Math.max(-1, Math.min(1, floatBuf[i]));
          out[i] = s < 0 ? s * 32768 : s * 32767;
        }
        return out;
      }
      const ratio = inRate / 16000;
      const newLen = Math.max(1, Math.round(floatBuf.length / ratio));
      const out = new Int16Array(newLen);
      let offsetResult = 0;
      let offsetBuffer = 0;
      while (offsetResult < newLen) {
        const nextOffsetBuffer = Math.min(floatBuf.length, Math.round((offsetResult + 1) * ratio));
        let accum = 0;
        let count = 0;
        for (let i = offsetBuffer; i < nextOffsetBuffer; i++) {
          accum += floatBuf[i];
          count++;
        }
        const avg = count > 0 ? accum / count : 0;
        const s = Math.max(-1, Math.min(1, avg));
        out[offsetResult] = s < 0 ? s * 32768 : s * 32767;
        offsetResult++;
        offsetBuffer = nextOffsetBuffer;
      }
      return out;
    }

    function encodeWav16k(chunks) {
      let totalSamples = 0;
      for (const c of chunks) totalSamples += c.length;
      const buffer = new ArrayBuffer(44 + totalSamples * 2);
      const view = new DataView(buffer);
      function writeStr(off, str) {
        for (let i = 0; i < str.length; i++) view.setUint8(off + i, str.charCodeAt(i));
      }
      writeStr(0, "RIFF");
      view.setUint32(4, 36 + totalSamples * 2, true);
      writeStr(8, "WAVE");
      writeStr(12, "fmt ");
      view.setUint32(16, 16, true);
      view.setUint16(20, 1, true);
      view.setUint16(22, 1, true);
      view.setUint32(24, 16000, true);
      view.setUint32(28, 32000, true);
      view.setUint16(32, 2, true);
      view.setUint16(34, 16, true);
      writeStr(36, "data");
      view.setUint32(40, totalSamples * 2, true);
      let offset = 44;
      for (const c of chunks) {
        for (let i = 0; i < c.length; i++) {
          view.setInt16(offset, c[i], true);
          offset += 2;
        }
      }
      return new Blob([buffer], { type: "audio/wav" });
    }

    async function sendVoiceTurn(wavBlob) {
      const wakeMode = !isAwakeNow();
      let myGen = turnGen;
      const ac = new AbortController();
      if (!wakeMode) {
        stopPlaybackAndStream();
        myGen = turnGen;
        currentAbort = ac;
        checkingWakeOnly = false;
        voicePhase = "Thinking";
        updateStatusDisplay(null);
      } else {
        checkingWakeOnly = true;
      }

      try {
        const voice = encodeURIComponent(getSelectedVoice());
        const res = await fetch("/api/voice_stream?voice=" + voice + "&wake=" + (wakeMode ? "1" : "0"), {
          method: "POST",
          headers: { "Content-Type": "audio/wav" },
          body: wavBlob,
          signal: ac.signal
        });
        if (!res.ok || !res.body) throw new Error("HTTP " + res.status);
        await consumeNdjsonStream(res, myGen, null);
      } catch (err) {
        if (err && err.name === "AbortError") return;
        if (!wakeMode) appendMsg("err", "Voice request failed");
      } finally {
        checkingWakeOnly = false;
        if (currentAbort === ac) currentAbort = null;
        if (sleepAfterTurn && pendingAudioCount === 0 && activeSources.length === 0) {
          sleepAfterTurn = false;
          awakeUntilMs = 0;
          ambientStep = 0;
          ambientPauseUntilMs = performance.now() + 4500;
        } else if (!sleepAfterTurn && liveOn && awakeUntilMs > 0 && pendingAudioCount === 0 && activeSources.length === 0) {
          awakeUntilMs = performance.now() + 12000;
        }
        if (uiElemHold && pendingAudioCount === 0 && activeSources.length === 0) {
          scheduleUiRevert();
        }
        if (liveOn && pendingAudioCount === 0 && activeSources.length === 0) {
          voicePhase = isAwakeNow() ? "Listening" : "";
          updateStatusDisplay(null);
        } else {
          syncOrbVisualState();
        }
      }
    }

    async function startLive(silent = false) {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        if (!silent) appendMsg("err", "Microphone requires HTTPS. Open https://" + window.location.hostname);
        syncKioskPillUi();
        return false;
      }
      const audioConstraints = {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1
      };
      try {
        if (navigator.mediaDevices.enumerateDevices) {
          const devs = await navigator.mediaDevices.enumerateDevices();
          const kinectDev = devs.find(d => d.kind === "audioinput" && /xbox|kinect|nui/i.test(d.label || ""));
          if (kinectDev && kinectDev.deviceId) {
            audioConstraints.deviceId = { ideal: kinectDev.deviceId };
          }
        }
      } catch (_) {}
      try {
        mediaStream = await navigator.mediaDevices.getUserMedia({
          audio: audioConstraints
        });
      } catch (_) {
        if (!silent) {
          appendMsg("err", "Microphone access denied");
          if (IS_KIOSK) showKioskCaption("Connect Kinect mic for voice", { ms: 3500 });
        }
        syncKioskPillUi();
        return false;
      }

      const tracks = mediaStream.getAudioTracks();
      if (tracks && tracks[0]) {
        tracks[0].onended = () => {
          if (liveOn) stopLive();
          if (IS_KIOSK && !kioskMuted) setTimeout(() => startLive(true), 1500);
        };
      }

      await ensureAudioCtx();

      micSource = audioCtx.createMediaStreamSource(mediaStream);
      processor = audioCtx.createScriptProcessor(4096, 1, 1);
      zeroGain = audioCtx.createGain();
      zeroGain.gain.value = 0;

      preRoll = [];
      speechChunks = [];
      speechSamples = 0;
      capturing = false;
      captureStartMs = 0;
      silenceStartMs = 0;
      bargeFrames = 0;
      startFrames = 0;
      cooldownUntilMs = 0;
      noiseFloor = 0.006;
      awakeUntilMs = 0;
      sleepAfterTurn = false;

      processor.onaudioprocess = (ev) => {
        if (!liveOn) return;
        const inputData = ev.inputBuffer.getChannelData(0);
        let sumSq = 0;
        for (let i = 0; i < inputData.length; i++) {
          sumSq += inputData[i] * inputData[i];
        }
        const rms = Math.sqrt(sumSq / inputData.length);
        rawMicRms = rms;
        const pcm16 = downsampleTo16k(inputData, audioCtx.sampleRate);
        const nowMs = performance.now();
        const busy = Boolean(currentAbort) || pendingAudioCount > 0 || activeSources.length > 0;

        if (busy) {
          const bargeThresh = Math.max(activeSources.length > 0 ? 0.085 : 0.055, noiseFloor * 5.0);
          if (rms > bargeThresh) {
            bargeFrames++;
            if (bargeFrames >= 5) {
              stopPlaybackAndStream();
              awakeUntilMs = nowMs + 20000;
              capturing = true;
              captureStartMs = nowMs;
              speechChunks = preRoll.slice();
              speechSamples = speechChunks.reduce((a, b) => a + b.length, 0);
              speechChunks.push(pcm16);
              speechSamples += pcm16.length;
              silenceStartMs = 0;
              bargeFrames = 0;
              startFrames = 0;
              voicePhase = "Listening...";
              updateStatusDisplay(null);
            }
          } else {
            bargeFrames = 0;
          }
          preRoll.push(pcm16);
          if (preRoll.length > 6) preRoll.shift();
          return;
        }

        if (!capturing) {
          preRoll.push(pcm16);
          if (preRoll.length > 6) preRoll.shift();
          noiseFloor = 0.92 * noiseFloor + 0.08 * Math.min(rms, 0.045);
          if (nowMs < cooldownUntilMs) {
            startFrames = 0;
            return;
          }
          const startThresh = Math.max(0.022, noiseFloor * 3.0);
          if (rms > startThresh) {
            startFrames++;
            if (startFrames >= 2) {
              capturing = true;
              captureStartMs = nowMs;
              speechChunks = preRoll.slice();
              speechSamples = speechChunks.reduce((a, b) => a + b.length, 0);
              silenceStartMs = 0;
              startFrames = 0;
              if (isAwakeNow()) {
                voicePhase = "Listening...";
                updateStatusDisplay(null);
              }
            }
          } else {
            startFrames = 0;
          }
          return;
        }

        speechChunks.push(pcm16);
        speechSamples += pcm16.length;

        const sustainThresh = Math.max(0.014, noiseFloor * 2.0);
        if (rms > sustainThresh) {
          silenceStartMs = 0;
        } else if (silenceStartMs === 0) {
          silenceStartMs = nowMs;
        }

        const timedOut = (nowMs - captureStartMs) >= 12000;
        const silenceDone = silenceStartMs > 0 && (nowMs - silenceStartMs) >= 550;
        if (silenceDone || timedOut) {
          capturing = false;
          silenceStartMs = 0;
          const chunks = speechChunks;
          const total = speechSamples;
          speechChunks = [];
          speechSamples = 0;
          const minSamples = isAwakeNow() ? 6400 : 4800;
          if (total >= minSamples) {
            const wavBlob = encodeWav16k(chunks);
            sendVoiceTurn(wavBlob);
          } else {
            voicePhase = isAwakeNow() ? "Listening" : "";
            updateStatusDisplay(null);
          }
        }
      };

      micSource.connect(processor);
      processor.connect(zeroGain);
      zeroGain.connect(audioCtx.destination);

      liveOn = true;
      voicePhase = "";
      if (liveBtn) liveBtn.classList.add("active");
      updateStatusDisplay(null);
      syncKioskPillUi();
      return true;
    }

    function stopLive() {
      liveOn = false;
      voicePhase = "";
      awakeUntilMs = 0;
      sleepAfterTurn = false;
      if (liveBtn) liveBtn.classList.remove("active");
      stopPlaybackAndStream();
      try { if (processor) processor.disconnect(); } catch (_) {}
      try { if (micSource) micSource.disconnect(); } catch (_) {}
      try { if (zeroGain) zeroGain.disconnect(); } catch (_) {}
      if (mediaStream) {
        mediaStream.getTracks().forEach(t => t.stop());
        mediaStream = null;
      }
      processor = null;
      micSource = null;
      zeroGain = null;
      updateStatusDisplay(null);
      syncKioskPillUi();
      pollState();
    }

    function toggleLive() {
      if (liveOn) stopLive();
      else startLive();
    }

    if (liveBtn) liveBtn.addEventListener("click", toggleLive);
    if (!IS_KIOSK) {
      canvas.addEventListener("click", toggleLive);
    } else {
      let ptrDown = false;
      let ptrX = 0, ptrY = 0;
      let lastMoveX = 0, lastMoveY = 0;
      let ptrDownMs = 0;
      let longPressTimer = null;
      let singleTapTimer = null;
      let lastTapMs = 0;
      let gestureConsumed = false;

      const handleSingleTap = async () => {
        kioskSwipeSeq++;
        uiElemHold = null;
        kioskCardIdx = 0;
        if (kioskCardRevertTimer) {
          clearTimeout(kioskCardRevertTimer);
          kioskCardRevertTimer = null;
        }
        ambientPauseUntilMs = 0;
        if (typeof window.lucaTriggerRipple === "function") {
          window.lucaTriggerRipple([56, 189, 248]);
        }
        if (kioskPillEl && kioskPillEl.classList.contains("open")) {
          closeKioskPill();
          return;
        }
        if (currentAbort || pendingAudioCount > 0 || activeSources.length > 0) {
          stopPlaybackAndStream();
          awakeUntilMs = performance.now() + 12000;
          voicePhase = "Listening";
          updateStatusDisplay(null);
          return;
        }
        if (liveOn) {
          awakeUntilMs = performance.now() + 12000;
          voicePhase = "Listening";
          updateStatusDisplay(null);
          return;
        }
        kioskMuted = false;
        const ok = await startLive(false);
        if (ok) {
          awakeUntilMs = performance.now() + 12000;
          voicePhase = "Listening";
          updateStatusDisplay(null);
        }
      };

      canvas.addEventListener("pointerdown", (ev) => {
        ptrDown = true;
        ptrX = ev.clientX;
        ptrY = ev.clientY;
        lastMoveX = ev.clientX;
        lastMoveY = ev.clientY;
        ptrDownMs = performance.now();
        gestureConsumed = false;
        if (longPressTimer) clearTimeout(longPressTimer);
        longPressTimer = setTimeout(() => {
          if (ptrDown) {
            gestureConsumed = true;
            openKioskPill();
          }
        }, 650);
      });

      canvas.addEventListener("pointermove", (ev) => {
        if (!ptrDown) return;
        const dx = ev.clientX - ptrX;
        const dy = ev.clientY - ptrY;
        lastMoveX = ev.clientX;
        lastMoveY = ev.clientY;
        if (Math.hypot(dx, dy) >= 18 && longPressTimer) {
          clearTimeout(longPressTimer);
          longPressTimer = null;
        }
        if (ptrY >= window.innerHeight - 105 && dy <= -40) {
          if (!gestureConsumed) {
            gestureConsumed = true;
            openKioskPill();
          }
          return;
        }
      });

      const finishPtr = (ev) => {
        if (!ptrDown) return;
        ptrDown = false;
        if (longPressTimer) {
          clearTimeout(longPressTimer);
          longPressTimer = null;
        }
        if (gestureConsumed || ev.type === "pointercancel") return;

        const nowMs = performance.now();
        const dt = nowMs - ptrDownMs;
        const dx = ev.clientX - ptrX;
        const dy = ev.clientY - ptrY;
        const dist = Math.hypot(dx, dy);

        if (Math.abs(dx) >= 60 && Math.abs(dx) > Math.abs(dy) * 1.2 && dt < 700) {
          if (singleTapTimer) {
            clearTimeout(singleTapTimer);
            singleTapTimer = null;
          }
          showKioskCard(kioskCardIdx + (dx < 0 ? 1 : -1));
          return;
        }

        if (dy >= 65 && dy > Math.abs(dx) * 1.2 && dt < 700) {
          if (singleTapTimer) {
            clearTimeout(singleTapTimer);
            singleTapTimer = null;
          }
          kioskSwipeSeq++;
          uiElemHold = null;
          kioskCardIdx = 0;
          if (kioskCardRevertTimer) {
            clearTimeout(kioskCardRevertTimer);
            kioskCardRevertTimer = null;
          }
          ambientPauseUntilMs = performance.now() + 12000;
          closeWebOverlay();
          closeKioskPill();
          stopPlaybackAndStream();
          syncOrbVisualState();
          return;
        }

        if (dist < 18 && dt < 350) {
          if ((nowMs - lastTapMs) <= 280) {
            lastTapMs = 0;
            if (singleTapTimer) {
              clearTimeout(singleTapTimer);
              singleTapTimer = null;
            }
            if (typeof window.lucaTriggerRipple === "function") {
              window.lucaTriggerRipple([251, 191, 36]);
            }
            runKioskAction({ action: "toggle_light" });
            return;
          }
          lastTapMs = nowMs;
          if (singleTapTimer) clearTimeout(singleTapTimer);
          singleTapTimer = setTimeout(() => {
            singleTapTimer = null;
            handleSingleTap();
          }, 260);
        }
      };

      canvas.addEventListener("pointerup", finishPtr);
      canvas.addEventListener("pointercancel", finishPtr);

      if (kpMicBtn) {
        kpMicBtn.addEventListener("click", async () => {
          if (liveOn) {
            kioskMuted = true;
            stopLive();
          } else {
            kioskMuted = false;
            await startLive(false);
          }
          openKioskPill();
        });
      }

      if (kpCamBtn) {
        kpCamBtn.addEventListener("click", () => {
          openKioskPill();
          if (typeof window.lucaTriggerRipple === "function") {
            window.lucaTriggerRipple([56, 189, 248]);
          }
          runKioskAction({ action: "toggle_camera" });
        });
      }

      if (kpLightBtn) {
        kpLightBtn.addEventListener("click", () => {
          openKioskPill();
          if (typeof window.lucaTriggerRipple === "function") {
            window.lucaTriggerRipple([251, 191, 36]);
          }
          runKioskAction({ action: "toggle_light" });
        });
      }

      if (kpFocusBtn) {
        kpFocusBtn.addEventListener("click", () => {
          openKioskPill();
          if (typeof window.lucaTriggerRipple === "function") {
            window.lucaTriggerRipple([52, 211, 153]);
          }
          runKioskAction({ action: "routine", name: "focus" });
        });
      }

      if (kpNightBtn) {
        kpNightBtn.addEventListener("click", () => {
          openKioskPill();
          if (typeof window.lucaTriggerRipple === "function") {
            window.lucaTriggerRipple([52, 211, 153]);
          }
          runKioskAction({ action: "routine", name: "goodnight" });
        });
      }

      if (kpDimBtn && kioskDimmerEl) {
        kpDimBtn.addEventListener("click", () => {
          closeKioskPill();
          kioskDimmerEl.classList.add("active");
        });
      }

      if (kioskDimmerEl) {
        kioskDimmerEl.addEventListener("click", () => {
          kioskDimmerEl.classList.remove("active");
        });
      }

      if (kpResetBtn) {
        kpResetBtn.addEventListener("click", () => {
          kioskSwipeSeq++;
          uiElemHold = null;
          kioskCardIdx = 0;
          if (kioskCardRevertTimer) {
            clearTimeout(kioskCardRevertTimer);
            kioskCardRevertTimer = null;
          }
          ambientPauseUntilMs = performance.now() + 12000;
          closeWebOverlay();
          stopPlaybackAndStream();
          closeKioskPill();
          syncOrbVisualState();
        });
      }

      if (kpReloadBtn) {
        kpReloadBtn.addEventListener("click", () => location.reload());
      }

      if (navigator.mediaDevices && navigator.mediaDevices.addEventListener) {
        navigator.mediaDevices.addEventListener("devicechange", () => {
          if (IS_KIOSK && !liveOn && !kioskMuted) startLive(true);
        });
      }

      setTimeout(() => {
        ensureAudioCtx().catch(() => {});
        if (!kioskMuted) startLive(true);
        syncKioskPillUi();
      }, 1200);

      setTimeout(() => { refreshAmbientWeather(); }, 2500);

      setInterval(() => {
        if (IS_KIOSK && !liveOn && !kioskMuted) startLive(true);
      }, 10000);

      setInterval(() => {
        syncKioskAmbient();
      }, 2500);
    }

    setInterval(() => {
      if (liveOn && awakeUntilMs > 0 && performance.now() >= awakeUntilMs) {
        if (!currentAbort && pendingAudioCount === 0 && activeSources.length === 0) {
          awakeUntilMs = 0;
          voicePhase = "";
          ambientStep = 0;
          ambientPauseUntilMs = performance.now() + 1500;
          updateStatusDisplay(null);
        }
      }
    }, 1000);

    async function loadChatHistory() {
      if (!HAS_CHAT_UI || !messagesEl) return;
      try {
        const res = await fetch("/api/history", { cache: "no-store" });
        if (!res.ok) return;
        const data = await res.json();
        const msgs = Array.isArray(data.messages) ? data.messages : [];
        for (const m of msgs) {
          if (m && m.content) {
            appendMsg(m.role === "user" ? "user" : "bot", m.content);
          }
        }
      } catch (_) {}
    }

    let lastEventId = -1;

    async function speakAlertText(text) {
      const voice = getSelectedVoice();
      if (!text || voice === "off") return;
      if (IS_KIOSK && (!audioCtx || audioCtx.state !== "running")) {
        try { await ensureAudioCtx(); } catch (_) {}
      }
      if (!audioCtx || audioCtx.state !== "running") return;
      if (pendingAudioCount > 0 || activeSources.length > 0 || (currentAbort && !checkingWakeOnly)) return;
      try {
        const res = await fetch("/api/speak", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text, voice })
        });
        if (!res.ok) return;
        const buf = await res.arrayBuffer();
        const decoded = await audioCtx.decodeAudioData(buf);
        const src = audioCtx.createBufferSource();
        src.buffer = decoded;
        src.connect(analyserNode || audioCtx.destination);
        const startAt = Math.max(audioCtx.currentTime + 0.02, nextPlayTime);
        nextPlayTime = startAt + decoded.duration;
        activeSources.push(src);
        syncOrbVisualState();
        src.onended = () => {
          activeSources = activeSources.filter(s => s !== src);
          syncOrbVisualState();
        };
        src.start(startAt);
      } catch (_) {}
    }

    async function pollEvents() {
      try {
        const after = lastEventId < 0 ? 0 : lastEventId;
        const res = await fetch("/api/events?after=" + after, { cache: "no-store" });
        if (!res.ok) return;
        const data = await res.json();
        const latest = Number(data.latest_id || 0);
        if (lastEventId < 0) {
          lastEventId = latest;
          return;
        }
        const evs = Array.isArray(data.events) ? data.events : [];
        for (const ev of evs) {
          if (ev.id > lastEventId) lastEventId = ev.id;
          if (ev.type === "timer_fired" || ev.type === "reminder_fired") {
            if (uiElemHold && uiElemHold.element === "timer" && ev.type === "timer_fired") {
              uiElemHold = null;
              syncOrbVisualState();
            }
            if (HAS_CHAT_UI && ev.text) appendMsg("bot", ev.text);
            else if (ev.text) showKioskCaption(ev.text, { ms: 9000 });
            speakAlertText(ev.text);
          } else if (ev.type === "briefing") {
            if (!uiElemHold) {
              uiElemHold = {
                element: "briefing",
                data: {
                  temp_c: ev.temp_c,
                  due_count: ev.due_count || 0,
                  last_seen: ev.last_seen || "NONE",
                  greeting: ev.greeting || "BRIEFING // DAILY"
                }
              };
              setOrbState("briefing", uiElemHold.data);
              scheduleUiRevert();
            }
            if (HAS_CHAT_UI && ev.text) appendMsg("bot", ev.text);
            else if (ev.text) showKioskCaption(ev.text, { ms: 9000 });
            if (ev.text) speakAlertText(ev.text);
          } else if (ev.type === "watchdog_alert") {
            if (HAS_CHAT_UI && ev.text) appendMsg("bot", ev.text);
            else if (ev.text) showKioskCaption(ev.text, { ms: 9000 });
            if (ev.text) speakAlertText(ev.text);
          } else if (ev.type === "stop_audio") {
            stopAudioOnly();
          } else if (ev.type === "greeting") {
            if (!uiElemHold) {
              uiElemHold = {
                element: "vision",
                data: { name: ev.name || "Unknown", distance_m: ev.distance_m, position: ev.position }
              };
              setOrbState("vision", uiElemHold.data);
              scheduleUiRevert();
            }
            if (!HAS_CHAT_UI && ev.text) showKioskCaption(ev.text, { ms: 9000 });
            if (ev.text) speakAlertText(ev.text);
          }
        }
      } catch (_) {}
    }

    if (HAS_CHAT_UI) loadChatHistory();
    pollState();
    pollEvents();
    setInterval(pollState, 1000);
    setInterval(pollEvents, 2000);
"""

WEB_VIEW_CSS = r"""
    .web-view {
      position: absolute;
      inset: 0;
      display: none;
      background: #020305;
      z-index: 20;
    }
    .web-view.open {
      display: block;
    }
    #web-frame {
      width: 100%;
      height: 100%;
      border: 0;
      display: block;
      background: #ffffff;
    }
    .pip-bar {
      position: absolute;
      top: 10px;
      left: 10px;
      display: flex;
      align-items: center;
      gap: 6px;
      z-index: 22;
    }
    .pip-chip {
      background: rgba(2, 3, 5, 0.84);
      border: 1px solid rgba(148, 163, 184, 0.25);
      color: #e2e8f0;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 11px;
      padding: 4px 10px;
      border-radius: 999px;
      text-decoration: none;
      backdrop-filter: blur(8px);
      cursor: pointer;
    }
    .pip-chip.ext {
      color: #38bdf8;
    }
    .pip-chip:hover:not(:disabled) {
      border-color: #38bdf8;
    }
    .pip-chip:disabled {
      opacity: 0.35;
      cursor: default;
    }
    #pip-orb {
      position: absolute;
      bottom: 14px;
      right: 14px;
      width: 64px;
      height: 64px;
      border-radius: 50%;
      background: #020305;
      border: 1px solid rgba(148, 163, 184, 0.35);
      box-shadow: 0 10px 28px rgba(0, 0, 0, 0.65);
      overflow: hidden;
      cursor: pointer;
      z-index: 22;
      padding: 0;
    }
    #pip-orb:hover {
      border-color: #38bdf8;
    }
    #pip-canvas {
      display: block;
      width: 100%;
      height: 100%;
    }
"""

WEB_VIEW_HTML = r"""
      <div id="web-view" class="web-view">
        <iframe id="web-frame" sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-presentation" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe>
        <div class="pip-bar">
          <button id="pip-back" type="button" class="pip-chip" title="Back">&#x2190;</button>
          <button id="pip-fwd" type="button" class="pip-chip" title="Forward">&#x2192;</button>
          <span id="pip-host" class="pip-chip">web</span>
          <a id="pip-ext" href="#" target="_blank" rel="noreferrer" class="pip-chip ext" title="Open in new tab">&#x2197;</a>
          <button id="pip-close-btn" type="button" class="pip-chip" title="Close to orb">&#x00D7;</button>
        </div>
        <button id="pip-orb" type="button" title="Return to L.U.C.A. Orb">
          <canvas id="pip-canvas"></canvas>
        </button>
      </div>
"""

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>L.U.C.A.</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    html, body {
      height: 100%;
      background: #020305;
      color: #e6ebf2;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }
    body {
      display: flex;
      flex-direction: column;
      height: 100vh;
      overflow: hidden;
    }
    header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 12px 18px;
      border-bottom: 1px solid #161b24;
      background: #07090d;
      flex-shrink: 0;
    }
    .brand {
      font-size: 15px;
      font-weight: 600;
      letter-spacing: 2px;
      color: #f8fafc;
    }
    .header-right {
      display: flex;
      align-items: center;
      gap: 10px;
    }
    select#voice-select, button.hdr-btn {
      background: #10141c;
      color: #d6deeb;
      border: 1px solid #222a38;
      border-radius: 7px;
      padding: 5px 10px;
      font-size: 12px;
      outline: none;
      cursor: pointer;
    }
    button.hdr-btn.active {
      background: #1d4ed8;
      border-color: #2563eb;
      color: #ffffff;
    }
    .status {
      display: flex;
      align-items: center;
      gap: 7px;
      font-size: 12px;
      color: #9ba6b5;
      margin-left: 4px;
    }
    .dot {
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background: #4b5563;
    }
    .dot.live { background: #22c55e; }
    .dot.voice { background: #38bdf8; }
    main {
      flex: 1;
      min-height: 0;
      display: grid;
      grid-template-columns: 1.35fr 1fr;
      gap: 14px;
      padding: 14px;
    }
    .card {
      background: #0a0d12;
      border: 1px solid #161b24;
      border-radius: 12px;
      overflow: hidden;
      min-height: 0;
      display: flex;
      flex-direction: column;
    }
    .stage-wrap {
      position: relative;
      flex: 1;
      display: flex;
      align-items: center;
      justify-content: center;
      background: #020305;
      min-height: 0;
    }
    #luca-canvas {
      display: block;
      width: 100%;
      height: 100%;
      cursor: pointer;
      touch-action: manipulation;
    }
    #kinect-feed {
      display: none;
      width: 100%;
      height: 100%;
      object-fit: contain;
    }
    .messages {
      flex: 1;
      overflow-y: auto;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }
    .msg {
      max-width: 86%;
      padding: 10px 13px;
      border-radius: 10px;
      font-size: 14px;
      line-height: 1.45;
      white-space: pre-wrap;
      word-break: break-word;
    }
    .msg.user {
      align-self: flex-end;
      background: #2563eb;
      color: #ffffff;
    }
    .msg.bot {
      align-self: flex-start;
      background: #141923;
      color: #e6ebf2;
    }
    .msg.err {
      align-self: flex-start;
      background: #33191d;
      color: #fca5a5;
    }
    form.input-bar {
      display: flex;
      gap: 8px;
      padding: 12px;
      border-top: 1px solid #161b24;
      background: #07090d;
    }
    input[type="text"] {
      flex: 1;
      background: #10141c;
      border: 1px solid #222a38;
      border-radius: 8px;
      color: #e6ebf2;
      padding: 10px 12px;
      font-size: 14px;
      outline: none;
      min-width: 0;
    }
    input[type="text"]:focus {
      border-color: #3b82f6;
    }
    form.input-bar button {
      background: #2563eb;
      color: #ffffff;
      border: none;
      border-radius: 8px;
      padding: 0 16px;
      font-size: 14px;
      font-weight: 500;
      cursor: pointer;
      flex-shrink: 0;
    }
    form.input-bar button:disabled {
      opacity: 0.55;
      cursor: default;
    }
    button.live-btn {
      background: #141923;
      color: #d6deeb;
      border: 1px solid #263040;
    }
    button.live-btn.active {
      background: #dc2626;
      border-color: #dc2626;
      color: #ffffff;
    }
    @media (max-width: 900px) {
      main {
        grid-template-columns: 1fr;
        grid-template-rows: 1fr 1fr;
      }
    }
__WEB_VIEW_CSS__
    body.kiosk-mode #kiosk-caption,
    body.kiosk-mode #kiosk-pill,
    body.kiosk-mode .pip-chip {
      backdrop-filter: none;
      -webkit-backdrop-filter: none;
      background: rgba(6, 10, 18, 0.92);
    }
  </style>
</head>
<body>
  <header>
    <div class="brand">L.U.C.A.</div>
    <div class="header-right">
      <button id="cam-pwr-btn" type="button" class="hdr-btn" title="Stop or start the Kinect cameras (mic stays active)">Stop Cam</button>
      <button id="cam-btn" type="button" class="hdr-btn">Cam</button>
      <select id="voice-select" title="Voice">
        <optgroup label="Male (US)">
          <option value="am_michael">Michael</option>
          <option value="am_fenrir">Fenrir</option>
          <option value="am_onyx">Onyx</option>
          <option value="am_echo">Echo</option>
          <option value="am_eric">Eric</option>
          <option value="am_liam">Liam</option>
          <option value="am_puck">Puck</option>
          <option value="am_adam">Adam</option>
        </optgroup>
        <optgroup label="Male (UK)">
          <option value="bm_george">George (UK)</option>
          <option value="bm_daniel">Daniel (UK)</option>
          <option value="bm_fable">Fable (UK)</option>
          <option value="bm_lewis">Lewis (UK)</option>
        </optgroup>
        <optgroup label="Female">
          <option value="af_heart" selected>Heart</option>
          <option value="af_bella">Bella</option>
          <option value="af_sky">Sky</option>
          <option value="bf_emma">Emma (UK)</option>
        </optgroup>
        <option value="off">Mute</option>
      </select>
      <div class="status">
        <span id="dot" class="dot"></span>
        <span id="status-text">Connecting</span>
      </div>
    </div>
  </header>
  <main>
    <section class="card">
      <div class="stage-wrap">
        <canvas id="luca-canvas"></canvas>
        <img id="kinect-feed" alt="Kinect stream">
__WEB_VIEW_HTML__
      </div>
    </section>
    <section class="card">
      <div id="messages" class="messages"></div>
      <form id="chat-form" class="input-bar">
        <input id="chat-input" type="text" placeholder="Talk to L.U.C.A..." autocomplete="off">
        <button id="send-btn" type="submit">Send</button>
        <button id="live-btn" type="button" class="live-btn">Live</button>
      </form>
    </section>
  </main>
  <script>
    const HAS_CHAT_UI = true;
__ORB_JS__
__VOICE_ENGINE_JS__
  </script>
</body>
</html>
""".replace("__WEB_VIEW_CSS__", WEB_VIEW_CSS).replace("__WEB_VIEW_HTML__", WEB_VIEW_HTML).replace("__ORB_JS__", ORB_JS).replace("__VOICE_ENGINE_JS__", VOICE_ENGINE_JS)

FACE_HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>L.U.C.A.</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    html, body {
      width: 100%;
      height: 100%;
      background: #020305;
      overflow: hidden;
      position: relative;
      user-select: none;
      -webkit-user-select: none;
      -webkit-touch-callout: none;
    }
    #luca-canvas {
      display: block;
      width: 100vw;
      height: 100vh;
      cursor: pointer;
      touch-action: manipulation;
    }
    #kiosk-caption {
      position: fixed;
      left: 50%;
      bottom: 26px;
      transform: translateX(-50%);
      max-width: min(82vw, 920px);
      padding: 10px 18px;
      border-radius: 14px;
      background: rgba(2, 3, 5, 0.78);
      border: 1px solid rgba(148, 163, 184, 0.16);
      color: rgba(226, 232, 240, 0.92);
      font: 400 18px/1.4 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      text-align: center;
      opacity: 0;
      pointer-events: none;
      transition: opacity 0.35s ease;
      z-index: 15;
      backdrop-filter: blur(10px);
    }
    #kiosk-caption.show { opacity: 1; }
    #kiosk-caption.user-echo { color: #38bdf8; }
    #kiosk-pill {
      position: fixed;
      left: 50%;
      bottom: 22px;
      transform: translate(-50%, 110px);
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 8px 12px;
      border-radius: 999px;
      background: rgba(8, 12, 20, 0.9);
      border: 1px solid rgba(148, 163, 184, 0.24);
      backdrop-filter: blur(14px);
      opacity: 0;
      pointer-events: none;
      transition: transform 0.25s ease, opacity 0.25s ease;
      z-index: 30;
    }
    #kiosk-pill.open {
      transform: translate(-50%, 0);
      opacity: 1;
      pointer-events: auto;
    }
    .kp-btn {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      min-height: 44px;
      padding: 0 16px;
      border-radius: 999px;
      background: rgba(255, 255, 255, 0.06);
      color: #e2e8f0;
      border: 1px solid rgba(148, 163, 184, 0.2);
      font: 500 14px/1 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      cursor: pointer;
    }
    #kp-mic-dot, #kp-cam-dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: #64748b;
    }
    #kp-mic-dot.live, #kp-cam-dot.live { background: #22c55e; }
    #kp-mic-dot.wait { background: #f59e0b; }
    #kp-mic-dot.muted, #kp-cam-dot.muted { background: #64748b; }
    #kiosk-dimmer {
      position: fixed;
      inset: 0;
      background: rgba(0, 0, 0, 0.93);
      opacity: 0;
      pointer-events: none;
      transition: opacity 0.35s ease;
      z-index: 40;
    }
    #kiosk-dimmer.active {
      opacity: 1;
      pointer-events: auto;
    }
    body.kiosk-mode #luca-canvas {
      touch-action: none;
    }
    #kiosk-dots {
      position: fixed;
      top: 18px;
      left: 50%;
      transform: translateX(-50%);
      display: flex;
      align-items: center;
      gap: 7px;
      opacity: 0;
      pointer-events: none;
      transition: opacity 0.35s ease;
      z-index: 16;
    }
    #kiosk-dots.show { opacity: 1; }
    .k-dot {
      width: 5px;
      height: 5px;
      border-radius: 50%;
      background: rgba(148, 163, 184, 0.35);
      transition: background 0.2s ease, transform 0.2s ease;
    }
    .k-dot.active {
      background: #38bdf8;
      transform: scale(1.35);
    }
    body.kiosk-mode .pip-chip {
      padding: 9px 15px;
      font-size: 14px;
    }
    body.kiosk-mode #pip-ext {
      display: none;
    }
__WEB_VIEW_CSS__
    body.kiosk-mode #kiosk-caption,
    body.kiosk-mode #kiosk-pill,
    body.kiosk-mode .pip-chip {
      backdrop-filter: none;
      -webkit-backdrop-filter: none;
      background: rgba(6, 10, 18, 0.92);
    }
  </style>
</head>
<body>
  <canvas id="luca-canvas"></canvas>
__WEB_VIEW_HTML__
  <div id="kiosk-dots" aria-hidden="true">
    <span class="k-dot active"></span><span class="k-dot"></span><span class="k-dot"></span>
    <span class="k-dot"></span><span class="k-dot"></span><span class="k-dot"></span><span class="k-dot"></span>
  </div>
  <div id="kiosk-caption" aria-live="polite"></div>
  <div id="kiosk-pill" role="toolbar" aria-label="Kiosk controls">
    <button id="kp-mic" type="button" class="kp-btn"><span id="kp-mic-dot" class="wait"></span><span id="kp-mic-label">No Mic</span></button>
    <button id="kp-cam" type="button" class="kp-btn"><span id="kp-cam-dot" class="live"></span><span id="kp-cam-label">Cam On</span></button>
    <button id="kp-light" type="button" class="kp-btn">Light</button>
    <button id="kp-focus" type="button" class="kp-btn">Focus</button>
    <button id="kp-night" type="button" class="kp-btn">Night</button>
    <button id="kp-dim" type="button" class="kp-btn">Dim</button>
    <button id="kp-reset" type="button" class="kp-btn">Orb</button>
    <button id="kp-reload" type="button" class="kp-btn">Reload</button>
  </div>
  <div id="kiosk-dimmer"></div>
  <script>
    const HAS_CHAT_UI = false;
__ORB_JS__
__VOICE_ENGINE_JS__
  </script>
</body>
</html>
""".replace("__WEB_VIEW_CSS__", WEB_VIEW_CSS).replace("__WEB_VIEW_HTML__", WEB_VIEW_HTML).replace("__ORB_JS__", ORB_JS).replace("__VOICE_ENGINE_JS__", VOICE_ENGINE_JS)


def _clean_whisper_text(raw_text: str, wav_bytes: bytes) -> str:
    cleaned = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", raw_text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned or not re.search(r"[A-Za-z0-9]", cleaned):
        return ""
    duration_s = max(0, len(wav_bytes) - 44) / 32000.0
    if duration_s < 1.1 and cleaned.lower().strip(".!?, ") in ("you", "thank you", "thanks"):
        return ""
    return cleaned


def _transcribe_wav(wav_bytes: bytes) -> str:
    boundary = f"----LucaForm{uuid.uuid4().hex[:12]}"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="audio.wav"\r\n'
        f"Content-Type: audio/wav\r\n\r\n"
    ).encode("utf-8") + wav_bytes + (
        f"\r\n--{boundary}\r\n"
        f'Content-Disposition: form-data; name="response_format"\r\n\r\njson'
        f"\r\n--{boundary}--\r\n"
    ).encode("utf-8")

    req = urllib.request.Request(
        WHISPER_URL,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return _clean_whisper_text(data.get("text") or "", wav_bytes)


def _synthesize_quick_tts(text: str, voice: str) -> bytes:
    payload = {"text": text, "voice": voice}
    req = urllib.request.Request(
        TTS_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        return resp.read()


def _fetch_web_proxy(raw_url: str, hint_title: str = ""):
    target = unquote((raw_url or "").strip())
    if not target.startswith(("http://", "https://")):
        return HTTPStatus.BAD_REQUEST, "text/plain; charset=utf-8", b"Invalid URL scheme"
    parsed = urlparse(target)
    host = (parsed.hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1") or host.startswith("169.254."):
        return HTTPStatus.FORBIDDEN, "text/plain; charset=utf-8", b"Refused local URL"

    if "wikipedia.org" in host or "wikimedia.org" in host:
        headers = {
            "User-Agent": "LUCA-Robot/1.0 (https://github.com/underbot)",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
    else:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,de;q=0.8",
            "Accept-Encoding": "identity",
            "Upgrade-Insecure-Requests": "1",
        }
    try:
        req = urllib.request.Request(target, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            final_url = resp.geturl()
            ctype = resp.headers.get("Content-Type") or "application/octet-stream"
            data = resp.read(2_000_000)
        if "html" in ctype.lower() or b"<html" in data[:600].lower():
            page_txt = data.decode("utf-8", errors="replace")
            page_txt = re.sub(
                r'<meta[^>]+http-equiv=["\']?Content-Security-Policy["\']?[^>]*>',
                "",
                page_txt,
                flags=re.IGNORECASE,
            )
            base_tag = f'<base href="{html.escape(final_url, quote=True)}" target="_self">'
            if re.search(r"<head[^>]*>", page_txt, flags=re.IGNORECASE):
                page_txt = re.sub(r"(<head[^>]*>)", r"\1" + base_tag, page_txt, count=1, flags=re.IGNORECASE)
            else:
                page_txt = base_tag + page_txt

            def _rewrite_anchor(m):
                pre, qchar, href, post = m.group(1), m.group(2), m.group(3), m.group(4)
                raw_h = html.unescape(href.strip())
                if not raw_h or raw_h.startswith(("#", "javascript:", "mailto:", "tel:", "data:", "/api/web_proxy")):
                    return m.group(0)
                abs_u = urllib.parse.urljoin(final_url, raw_h)
                if not abs_u.startswith(("http://", "https://")):
                    return m.group(0)
                proxied = "/api/web_proxy?url=" + urllib.parse.quote(abs_u, safe="")
                clean_pre = re.sub(r'\s+target=["\'][^"\']*["\']', "", pre, flags=re.IGNORECASE)
                clean_post = re.sub(r'\s+target=["\'][^"\']*["\']', "", post, flags=re.IGNORECASE)
                return f"<a{clean_pre}href={qchar}{proxied}{qchar}{clean_post} target=\"_self\">"

            page_txt = re.sub(
                r"<a(\s[^>]*?)href=(['\"])([^'\"]*)\2([^>]*)>",
                _rewrite_anchor,
                page_txt,
                flags=re.IGNORECASE | re.DOTALL,
            )
            nav_script = (
                "<script>(function(){try{window.parent.postMessage({type:'luca_web_loaded',url:"
                + json.dumps(final_url)
                + ",title:document.title||''},'*');}catch(_){}"
                + "window.addEventListener('message',function(e){if(!e||!e.data||e.data.type!=='luca_web_cmd')return;"
                + "var a=e.data.action,t=(e.data.target||'').toLowerCase();"
                + "if(a==='scroll_down')window.scrollBy({top:Math.round(window.innerHeight*0.75),behavior:'smooth'});"
                + "else if(a==='scroll_up')window.scrollBy({top:-Math.round(window.innerHeight*0.75),behavior:'smooth'});"
                + "else if(a==='scroll_top')window.scrollTo({top:0,behavior:'smooth'});"
                + "else if(a==='scroll_bottom')window.scrollTo({top:document.body.scrollHeight,behavior:'smooth'});"
                + "else if(a==='click'&&t){var els=document.querySelectorAll('a,button,[role=button]');"
                + "for(var i=0;i<els.length;i++){var txt=(els[i].textContent||'').trim().toLowerCase();"
                + "if(txt&&txt.indexOf(t)!==-1){els[i].click();break;}}}"
                + "});})();</script>"
            )
            if re.search(r"</body>", page_txt, flags=re.IGNORECASE):
                page_txt = re.sub(r"</body>", nav_script + "</body>", page_txt, count=1, flags=re.IGNORECASE)
            else:
                page_txt += nav_script
            return HTTPStatus.OK, "text/html; charset=utf-8", page_txt.encode("utf-8")
        return HTTPStatus.OK, ctype, data
    except Exception as exc:
        status_code = getattr(exc, "code", None)
        display_host = html.escape(host or urlparse(target).netloc or "website")
        esc_url = html.escape(target, quote=True)
        esc_title = html.escape((hint_title or "").strip() or display_host)
        if status_code in (401, 403, 429, 451, 503):
            subtitle = "This site blocks embedded preview in L.U.C.A.'s browser."
            detail = f"External preview available ({display_host})"
        else:
            subtitle = "Inline preview isn't available for this page."
            detail = html.escape(str(exc))[:140]
        err_html = (
            "<!DOCTYPE html><html><body style='margin:0;min-height:100vh;display:flex;align-items:center;"
            "justify-content:center;background:#020305;color:#e2e8f0;font-family:system-ui,-apple-system,sans-serif;'>"
            "<div style='max-width:440px;width:calc(100% - 40px);padding:26px 28px;border-radius:18px;"
            "background:rgba(15,23,42,0.55);border:1px solid rgba(148,163,184,0.18);text-align:center;"
            "box-shadow:0 20px 50px rgba(0,0,0,0.6);'>"
            f"<div style='display:inline-block;padding:4px 10px;border-radius:999px;font-size:11px;"
            f"letter-spacing:0.06em;text-transform:uppercase;color:#38bdf8;background:rgba(56,189,248,0.12);"
            f"border:1px solid rgba(56,189,248,0.22);margin-bottom:14px;'>{display_host}</div>"
            f"<h3 style='margin:0 0 8px 0;font-size:18px;font-weight:600;color:#f8fafc;'>{esc_title}</h3>"
            f"<p style='margin:0 0 6px 0;font-size:13.5px;line-height:1.5;color:#94a3b8;'>{subtitle}</p>"
            f"<p style='margin:0 0 20px 0;font-size:11.5px;color:#64748b;'>{detail}</p>"
            f"<a href='{esc_url}' target='_blank' rel='noreferrer' style='display:inline-flex;align-items:center;"
            f"gap:6px;padding:10px 18px;border-radius:999px;background:#0ea5e9;color:#020617;font-size:13px;"
            f"font-weight:600;text-decoration:none;'>Open in New Tab &#x2197;</a>"
            "</div></body></html>"
        ).encode("utf-8")
        return HTTPStatus.OK, "text/html; charset=utf-8", err_html


class DashboardBridge(Node):
    """Bridges ROS 2 Kinect annotated frames, world_state, live orb state, and AI chat to HTTP."""

    def __init__(self):
        super().__init__("underbot_dashboard")
        self._stop_event = threading.Event()
        self._frame_cond = threading.Condition()
        self._latest_jpeg = None
        self._frame_seq = 0

        self._state_lock = threading.Lock()
        self._latest_state = {"fresh": False, "people_detected": []}
        self._state_ts = 0.0

        self._ui_lock = threading.Lock()
        self._ui_state = "idle"
        self._ui_data = None
        self._ui_until = 0.0
        self._web_seq = 0

        self._pending_lock = threading.Lock()
        self._pending = {}
        self._cam_active_cache = True
        self._cam_active_ts = 0.0

        sensor_qos = QoSProfile(
            reliability=ReliabilityPolicy.RELIABLE,
            history=HistoryPolicy.KEEP_LAST,
            depth=2,
        )
        cmd_qos = QoSProfile(
            reliability=ReliabilityPolicy.RELIABLE,
            history=HistoryPolicy.KEEP_LAST,
            depth=10,
        )

        self.create_subscription(
            CompressedImage, "/perception/kinect/annotated/compressed", self._on_frame, sensor_qos
        )
        self.create_subscription(String, "/station/ai/world_state", self._on_state, cmd_qos)
        self.create_subscription(String, "/station/ai/response", self._on_response, cmd_qos)
        self._pub_req = self.create_publisher(String, "/station/ai/request", cmd_qos)

    def stop(self):
        self._stop_event.set()
        with self._frame_cond:
            self._frame_cond.notify_all()

    def set_ui_state(self, state: str, data=None, hold_s: float = 0.0):
        with self._ui_lock:
            if state == "web":
                self._web_seq += 1
            self._ui_state = state
            self._ui_data = data
            self._ui_until = (time.monotonic() + hold_s) if hold_s > 0 else 0.0

    def _on_frame(self, msg: CompressedImage):
        data = bytes(msg.data)
        with self._frame_cond:
            self._latest_jpeg = data
            self._frame_seq += 1
            self._frame_cond.notify_all()

    def _on_state(self, msg: String):
        try:
            parsed = json.loads(msg.data)
        except Exception:
            return
        with self._state_lock:
            self._latest_state = parsed
            self._state_ts = time.monotonic()

    def _on_response(self, msg: String):
        try:
            parsed = json.loads(msg.data)
        except Exception:
            return
        req_id = parsed.get("id")
        if not req_id:
            return
        with self._pending_lock:
            entry = self._pending.get(req_id)
            if entry is not None:
                event, box = entry
                box["payload"] = parsed
                event.set()

    def wait_for_frame(self, last_seq: int, timeout: float = 2.0):
        with self._frame_cond:
            if self._frame_seq == last_seq and not self._stop_event.is_set():
                self._frame_cond.wait(timeout=timeout)
            return self._frame_seq, self._latest_jpeg

    def invalidate_camera_cache(self):
        self._cam_active_ts = 0.0

    def is_camera_active(self, force: bool = False) -> bool:
        now = time.monotonic()
        if not force and (now - self._cam_active_ts) < 2.0:
            return self._cam_active_cache
        try:
            cp = subprocess.run(
                ["systemctl", "is-active", "--quiet", "underbot-kinect2.service"],
                capture_output=True,
                timeout=2,
            )
            active = (cp.returncode == 0)
        except Exception:
            active = self._cam_active_cache
        self._cam_active_cache = active
        self._cam_active_ts = now
        if not active:
            with self._frame_cond:
                self._latest_jpeg = None
        return active

    def get_state(self) -> dict:
        with self._state_lock:
            state = dict(self._latest_state)
            age = (time.monotonic() - self._state_ts) if self._state_ts > 0 else None
        if age is None or age > 5.0:
            state["fresh"] = False
        now = time.monotonic()
        with self._ui_lock:
            if self._ui_until > 0 and now >= self._ui_until:
                self._ui_state = "idle"
                self._ui_data = None
                self._ui_until = 0.0
            state["ui_state"] = self._ui_state
            state["ui_data"] = self._ui_data
            state["web_seq"] = self._web_seq
        state["camera_active"] = self.is_camera_active()
        return state

    def ask_ai(self, text: str, timeout: float = 65.0) -> dict:
        req_id = str(uuid.uuid4())[:8]
        event = threading.Event()
        box = {}
        with self._pending_lock:
            self._pending[req_id] = (event, box)
        try:
            msg = String()
            msg.data = json.dumps({"id": req_id, "text": text}, ensure_ascii=False)
            self._pub_req.publish(msg)
            if not event.wait(timeout=timeout):
                return {"ok": False, "error": "Timed out waiting for AI response"}
            return box.get("payload") or {"ok": False, "error": "Empty AI response"}
        finally:
            with self._pending_lock:
                self._pending.pop(req_id, None)


def make_handler(bridge: DashboardBridge):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def _send_bytes(self, status: int, content_type: str, body: bytes):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status: int, obj: dict):
            self._send_bytes(
                status,
                "application/json; charset=utf-8",
                json.dumps(obj, ensure_ascii=False).encode("utf-8"),
            )

        def _proxy_chat_stream(self, payload: dict, prefix_line: bytes = None):
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()

            held_elem = None
            spoke = False

            def emit_line(raw_line: bytes):
                self.wfile.write(raw_line)
                self.wfile.flush()

            bridge.set_ui_state("thinking")
            try:
                if prefix_line:
                    emit_line(prefix_line)
                req = urllib.request.Request(
                    AI_STREAM_URL,
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=75) as upstream:
                    while True:
                        line = upstream.readline()
                        if not line:
                            break
                        try:
                            ev = json.loads(line.decode("utf-8", errors="ignore"))
                            ev_type = ev.get("type")
                            if ev_type == "ui_element" and ev.get("element") == "web":
                                held_elem = ("web", ev.get("data"))
                                bridge.set_ui_state("web", held_elem[1], hold_s=0.0)
                            elif ev_type == "ui_element" and ev.get("element") == "orb":
                                held_elem = None
                                bridge.set_ui_state("idle")
                            elif ev_type == "ui_element" and ev.get("element") == "timer":
                                held_elem = ("timer", ev.get("data"))
                                dur = float((ev.get("data") or {}).get("duration_s") or 60)
                                bridge.set_ui_state("timer", held_elem[1], hold_s=dur + 2.0)
                            elif ev_type == "ui_element" and ev.get("element") in ("weather", "vision"):
                                held_elem = (ev["element"], ev.get("data"))
                                bridge.set_ui_state(held_elem[0], held_elem[1], hold_s=15.0)
                            elif ev_type == "audio":
                                spoke = True
                                if not held_elem:
                                    bridge.set_ui_state("speaking", hold_s=8.0)
                            elif ev_type == "done":
                                if held_elem and held_elem[0] == "web":
                                    bridge.set_ui_state("web", held_elem[1], hold_s=0.0)
                                elif held_elem and held_elem[0] == "timer":
                                    dur = float((held_elem[1] or {}).get("duration_s") or 60)
                                    bridge.set_ui_state("timer", held_elem[1], hold_s=dur)
                                elif held_elem:
                                    bridge.set_ui_state(held_elem[0], held_elem[1], hold_s=6.0)
                                elif spoke:
                                    bridge.set_ui_state("speaking", hold_s=2.5)
                                else:
                                    bridge.set_ui_state("idle")
                        except Exception:
                            pass
                        emit_line(line)
            except (BrokenPipeError, ConnectionResetError, OSError):
                if not held_elem:
                    bridge.set_ui_state("idle")
                return
            except Exception as exc:
                bridge.set_ui_state("idle")
                try:
                    emit_line((json.dumps({"type": "error", "error": str(exc)}) + "\n").encode("utf-8"))
                except OSError:
                    pass

        def do_GET(self):
            parsed_url = urlparse(self.path)
            path = parsed_url.path
            if path == "/":
                self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", HTML_PAGE.encode("utf-8"))
                return
            if path == "/face":
                self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", FACE_HTML_PAGE.encode("utf-8"))
                return
            if path == "/api/web_proxy":
                qs = parse_qs(parsed_url.query)
                target = (qs.get("url") or [""])[0]
                hint_title = (qs.get("title") or [""])[0]
                st, ctype, body = _fetch_web_proxy(target, hint_title=hint_title)
                self._send_bytes(st, ctype, body)
                return
            if path == "/api/state":
                self._send_json(HTTPStatus.OK, bridge.get_state())
                return
            if path == "/api/history":
                try:
                    with urllib.request.urlopen(AI_HISTORY_URL, timeout=5) as resp:
                        body = resp.read()
                    self._send_bytes(HTTPStatus.OK, "application/json; charset=utf-8", body)
                except Exception as exc:
                    self._send_json(HTTPStatus.OK, {"messages": [], "error": str(exc)})
                return
            if path == "/api/events":
                try:
                    target = AI_EVENTS_URL + (("?" + parsed_url.query) if parsed_url.query else "")
                    with urllib.request.urlopen(target, timeout=5) as resp:
                        body = resp.read()
                    self._send_bytes(HTTPStatus.OK, "application/json; charset=utf-8", body)
                except Exception as exc:
                    self._send_json(HTTPStatus.OK, {"latest_id": 0, "events": [], "error": str(exc)})
                return
            if path == "/api/kiosk_card":
                try:
                    target = AI_KIOSK_CARD_URL + (("?" + parsed_url.query) if parsed_url.query else "")
                    with urllib.request.urlopen(target, timeout=8) as resp:
                        body = resp.read()
                    self._send_bytes(HTTPStatus.OK, "application/json; charset=utf-8", body)
                except Exception as exc:
                    self._send_json(HTTPStatus.OK, {"ok": False, "error": str(exc)})
                return
            if path == "/stream.mjpg":
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                self.end_headers()
                last_seq = -1
                try:
                    while rclpy.ok() and not bridge._stop_event.is_set():
                        seq, jpg = bridge.wait_for_frame(last_seq, timeout=1.0)
                        if bridge._stop_event.is_set():
                            break
                        if jpg is None or seq == last_seq:
                            continue
                        last_seq = seq
                        part = (
                            b"--frame\r\n"
                            b"Content-Type: image/jpeg\r\n"
                            + f"Content-Length: {len(jpg)}\r\n\r\n".encode("ascii")
                            + jpg
                            + b"\r\n"
                        )
                        self.wfile.write(part)
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self):
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/api/kiosk_action":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    raw = self.rfile.read(min(length, 16384))
                    try:
                        act_name = str(json.loads(raw.decode("utf-8")).get("action") or "").lower()
                    except Exception:
                        act_name = ""
                    req = urllib.request.Request(
                        AI_KIOSK_ACTION_URL,
                        data=raw,
                        headers={"Content-Type": "application/json"},
                    )
                    with urllib.request.urlopen(req, timeout=16) as resp:
                        body = resp.read()
                    if "camera" in act_name:
                        bridge.invalidate_camera_cache()
                        bridge.is_camera_active(force=True)
                    self._send_bytes(HTTPStatus.OK, "application/json; charset=utf-8", body)
                except Exception as exc:
                    self._send_json(HTTPStatus.OK, {"ok": False, "error": str(exc)})
                return

            if path == "/api/chat":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    raw = self.rfile.read(min(length, 65536))
                    payload = json.loads(raw.decode("utf-8"))
                    text = str(payload.get("text") or "").strip()
                except Exception:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON body"})
                    return
                if not text:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Empty message"})
                    return
                result = bridge.ask_ai(text)
                self._send_json(HTTPStatus.OK, result)
                return

            if path == "/api/speak":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    raw = self.rfile.read(min(length, 16384))
                    payload = json.loads(raw.decode("utf-8"))
                    text = str(payload.get("text") or "").strip()
                    voice = str(payload.get("voice") or "af_heart").strip()
                except Exception:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON body"})
                    return
                if not text or voice == "off":
                    self.send_response(HTTPStatus.NO_CONTENT)
                    self.end_headers()
                    return
                try:
                    wav_bytes = _synthesize_quick_tts(text, voice)
                    self._send_bytes(HTTPStatus.OK, "audio/wav", wav_bytes)
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"ok": False, "error": str(exc)})
                return

            if path == "/api/chat_stream":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    raw = self.rfile.read(min(length, 65536))
                    payload = json.loads(raw.decode("utf-8"))
                    text = str(payload.get("text") or "").strip()
                    voice = payload.get("voice") or "af_heart"
                    speak = bool(payload.get("speak", True)) and voice != "off"
                except Exception:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON body"})
                    return
                if not text:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Empty message"})
                    return
                bridge.get_logger().info(f"/api/chat_stream speak={speak} voice={voice} chars={len(text)}")
                self._proxy_chat_stream({"text": text, "speak": speak, "voice": voice})
                return

            if path == "/api/voice_stream":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if length <= 44 or length > 10_000_000:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid audio size"})
                        return
                    wav_bytes = self.rfile.read(length)
                except Exception:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Failed reading audio"})
                    return

                qs = parse_qs(parsed.query)
                voice = (qs.get("voice") or ["af_heart"])[0]
                speak = voice != "off"
                wake = (qs.get("wake") or ["0"])[0] == "1"
                bridge.get_logger().info(f"/api/voice_stream bytes={len(wav_bytes)} wake={wake} speak={speak} voice={voice}")

                try:
                    transcript = _transcribe_wav(wav_bytes)
                except Exception as exc:
                    self._send_json(HTTPStatus.OK, {"type": "error", "error": str(exc)})
                    return

                if not transcript:
                    self._send_bytes(
                        HTTPStatus.OK,
                        "application/x-ndjson; charset=utf-8",
                        b'{"type":"empty"}\n',
                    )
                    return

                prefix_events = []
                prompt_text = transcript
                if wake:
                    if not WAKE_RE.search(transcript):
                        self._send_bytes(
                            HTTPStatus.OK,
                            "application/x-ndjson; charset=utf-8",
                            b'{"type":"ignored"}\n',
                        )
                        return
                    cleaned = WAKE_STRIP_RE.sub("", transcript, count=1).strip()
                    prefix_events.append({"type": "awake"})
                    prefix_events.append({"type": "transcript", "text": transcript})
                    if not cleaned:
                        lines = [json.dumps(ev, ensure_ascii=False) + "\n" for ev in prefix_events]
                        lines.append(json.dumps({"type": "delta", "text": "Yes?"}) + "\n")
                        if speak:
                            try:
                                wav_out = _synthesize_quick_tts("Yes?", voice)
                                lines.append(
                                    json.dumps(
                                        {"type": "audio", "seq": 0, "wav_b64": base64.b64encode(wav_out).decode("ascii")}
                                    )
                                    + "\n"
                                )
                            except Exception:
                                pass
                        lines.append(json.dumps({"type": "done", "text": "Yes?"}) + "\n")
                        self._send_bytes(
                            HTTPStatus.OK,
                            "application/x-ndjson; charset=utf-8",
                            "".join(lines).encode("utf-8"),
                        )
                        return
                    prompt_text = cleaned
                    prefix_events.append({"type": "sleep"})
                else:
                    prefix_events.append({"type": "transcript", "text": transcript})
                    prefix_events.append({"type": "sleep"})

                prefix = "".join(json.dumps(ev, ensure_ascii=False) + "\n" for ev in prefix_events).encode("utf-8")
                self._proxy_chat_stream({"text": prompt_text, "speak": speak, "voice": voice}, prefix_line=prefix)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    return Handler


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    rclpy.init()
    bridge = DashboardBridge()
    executor = SingleThreadedExecutor()
    executor.add_node(bridge)

    spin_thread = threading.Thread(target=executor.spin, daemon=True)
    spin_thread.start()

    server = ReusableThreadingHTTPServer(("0.0.0.0", 8000), make_handler(bridge))

    def _on_sigterm(_signum, _frame):
        bridge.stop()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _on_sigterm)
    bridge.get_logger().info("L.U.C.A. dashboard listening on http://0.0.0.0:8000")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        bridge.stop()
        server.server_close()
        try:
            executor.shutdown()
        except Exception:
            pass
        bridge.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
