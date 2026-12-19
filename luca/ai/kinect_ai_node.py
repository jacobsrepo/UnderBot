#!/usr/bin/env python3
"""UnderBot Kinect AI node: Kinect v2 RGB/Depth + PostgreSQL CRUD tools + LM Studio + Streaming."""

import asyncio
import base64
import email
from email.header import decode_header
import html
import imaplib
import json
import math
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from collections import deque
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

import cv2
import numpy as np
import psycopg
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage, Image
from std_msgs.msg import String

PERCEPTION_DIR = Path(os.environ.get("PERCEPTION_DIR", "/home/underbot/UnderBot/perception"))
if str(PERCEPTION_DIR) not in sys.path:
    sys.path.insert(0, str(PERCEPTION_DIR))

from memory import face, person_context, store  # noqa: E402


DB_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "add_person",
            "description": "Add a new person (and optional profile fields and live camera face) to the PostgreSQL database.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Person's full name."},
                    "occupation": {"type": "string"},
                    "location": {"type": "string"},
                    "project_role": {"type": "string"},
                    "short_bio": {"type": "string"},
                    "interests": {"type": "array", "items": {"type": "string"}},
                    "organization": {"type": "string"},
                    "notes": {"type": "string"},
                    "capture_face": {"type": "boolean", "description": "If true, enroll the single visible face from the live camera."},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_person_profile",
            "description": "Update, edit, or clear profile information (or rename) for an existing person in PostgreSQL.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Existing person's name or unique first name."},
                    "new_name": {"type": "string", "description": "Optional new canonical name for the person."},
                    "occupation": {"type": "string"},
                    "location": {"type": "string"},
                    "project_role": {"type": "string"},
                    "short_bio": {"type": "string"},
                    "interests": {"type": "array", "items": {"type": "string"}},
                    "organization": {"type": "string"},
                    "notes": {"type": "string", "description": "Replaces notes when given."},
                    "append_note": {"type": "string", "description": "Appends text onto existing notes instead of overwriting."},
                    "metadata": {"type": "object"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "enroll_visible_face",
            "description": "Capture the single visible face from the live Kinect camera and store its face embedding for a person.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Person's name (existing or new)."},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_person",
            "description": "Remove/deactivate a person and their face embeddings from PostgreSQL when explicitly asked by the user.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_note",
            "description": "Save or update a general non-person fact or reminder in PostgreSQL robot_notes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "Short topic/key name."},
                    "value": {"type": "string", "description": "Fact or note content."},
                },
                "required": ["key", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_note",
            "description": "Delete a saved general note from PostgreSQL robot_notes by key.",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                },
                "required": ["key"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Fetch live current weather and daily high/low forecast for a city (defaults to Weingarten).",
            "parameters": {
                "type": "object",
                "properties": {
                    "place": {"type": "string", "description": "City or place name (defaults to Weingarten)."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_scene",
            "description": "Inspect the latest live Kinect camera scene, detected people, distances, and positions.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_pi_status",
            "description": "Read Raspberry Pi CPU temperature, load average, memory, disk usage, uptime, IP addresses, and service states.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_pi_command",
            "description": (
                "Execute any shell command on the Raspberry Pi (supports systemd services, packages, networking, ROS 2, "
                "GPIO/hardware, processes, logs, and system administration). Set use_sudo=true for root privileges "
                "(passwordless sudo is enabled). For reboot/shutdown, run asynchronously e.g. "
                "\"nohup bash -c 'sleep 2 && sudo -n reboot' >/dev/null 2>&1 &\" so you can reply first."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Bash command to run on the Raspberry Pi."},
                    "use_sudo": {"type": "boolean", "description": "Run with passwordless sudo root privileges."},
                    "timeout_s": {"type": "integer", "description": "Timeout in seconds (1 to 120, default 30)."},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_pi_file",
            "description": "Read a text file from the Raspberry Pi filesystem (uses sudo fallback for protected files).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute file path on the Raspberry Pi."},
                    "max_bytes": {"type": "integer", "description": "Maximum bytes to return (default 16000, max 32000)."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_pi_file",
            "description": "Create, overwrite, or append text to a file on the Raspberry Pi (supports use_sudo=true for system files).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute file path on the Raspberry Pi."},
                    "content": {"type": "string", "description": "Text content to write."},
                    "append": {"type": "boolean", "description": "Append instead of overwriting."},
                    "use_sudo": {"type": "boolean", "description": "Write with sudo root privileges."},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": (
                "Search the live internet for news, facts, documentation, or websites. "
                "When show_page is true (default), displays the top matching webpage directly on L.U.C.A.'s screen."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Web search query."},
                    "show_page": {"type": "boolean", "description": "Display the top result page on screen (default true)."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_webpage",
            "description": (
                "Fetch and read a specific http:// or https:// webpage URL, and optionally display it on L.U.C.A.'s screen."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Full http:// or https:// URL to open and read."},
                    "show_page": {"type": "boolean", "description": "Display the webpage on screen (default true)."},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_webpage",
            "description": "Close any open webpage view and return the screen to L.U.C.A.'s full orb.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "navigate_webpage",
            "description": (
                "Control the currently open embedded webpage: scroll_down, scroll_up, scroll_top, scroll_bottom, "
                "back, forward, or click a visible link/button by text."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "description": "One of: scroll_down, scroll_up, scroll_top, scroll_bottom, back, forward, click.",
                    },
                    "target": {
                        "type": "string",
                        "description": "Visible link or button text to click when action is click.",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_timer",
            "description": "Set a countdown timer or reminder stored in PostgreSQL and show a live countdown timer on L.U.C.A.'s orb.",
            "parameters": {
                "type": "object",
                "properties": {
                    "duration_seconds": {"type": "integer", "description": "Duration in seconds (e.g. 60 for 1 minute, 300 for 5 minutes)."},
                    "label": {"type": "string", "description": "Optional short label for the timer or reminder."},
                },
                "required": ["duration_seconds"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_timers",
            "description": "List all active unfired countdown timers and remaining seconds.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_timer",
            "description": "Cancel an active timer by label or 'all' to cancel all active timers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Timer label to cancel, or 'all' (defaults to latest active timer)."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_auto_greet",
            "description": "Enable or disable automatic Kinect greetings when a known person walks into view.",
            "parameters": {
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean", "description": "True to enable auto-greetings, false to disable."},
                },
                "required": ["enabled"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_pc",
            "description": (
                "Control the user's Windows desktop PC (ambro-pc) over SSH: get system/GPU/RAM status, "
                "control media playback or volume, open a URL in its desktop browser, launch an app, or run PowerShell."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "description": "One of: status, media_play_pause, media_next, media_prev, volume_up, volume_down, volume_mute, open_url, launch_app, run_command.",
                    },
                    "target": {
                        "type": "string",
                        "description": "URL for open_url, app name (e.g. spotify, chrome, lmstudio) for launch_app, or PowerShell snippet for run_command.",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_smart_device",
            "description": "Register or update a smart home device/hub in PostgreSQL smart_devices.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Friendly device name (e.g. 'desk lamp', 'bedroom bulb')."},
                    "device_type": {"type": "string", "description": "One of: tapo, kasa, home_assistant, shelly, tasmota, wled, hue, webhook."},
                    "endpoint": {"type": "string", "description": "Device IP (e.g. 192.168.0.26) or URL (e.g. http://192.168.1.50)."},
                    "entity_id": {"type": "string", "description": "Home Assistant entity_id or optional TP-Link username."},
                    "token": {"type": "string", "description": "Bearer token or optional password if required."},
                },
                "required": ["name", "device_type", "endpoint"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "discover_smart_devices",
            "description": "Scan the local Wi-Fi/LAN for TP-Link Tapo and Kasa smart bulbs/plugs and save them to PostgreSQL.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "smart_home_control",
            "description": (
                "Control registered smart home devices (TP-Link Tapo/Kasa bulbs & plugs, Home Assistant entities, "
                "Shelly/Tasmota/WLED/Hue/webhooks) or list registered devices."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "device": {"type": "string", "description": "Device name, alias, IP, or entity_id (use 'all' when action is list_devices)."},
                    "action": {"type": "string", "description": "One of: list_devices, turn_on, turn_off, toggle, set_brightness, set_color, status."},
                    "value": {"type": "string", "description": "Brightness percentage (0-100) for set_brightness, or color name (red/blue/green/warm/cool/white/purple/cyan/yellow/orange/pink) for set_color."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_nearby_places",
            "description": (
                "Find nearby restaurants, cafes, fast food, supermarkets, shops, pharmacies, or landmarks "
                "using OpenStreetMap and display an interactive map pin. Defaults to Weingarten / Ravensburg, Germany "
                "when city is omitted."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "What to find, e.g. 'McDonald\\'s', 'restaurant', 'pharmacy', 'supermarket'."},
                    "city": {"type": "string", "description": "Optional city or area. Defaults to Weingarten / Ravensburg when omitted."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "play_music",
            "description": (
                "Search for music, songs, playlists, or a YouTube URL and play it directly "
                "inside L.U.C.A.'s dashboard player."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Song name, artist, mood/genre (e.g. 'lofi hip hop', 'Blinding Lights The Weeknd'), or a YouTube URL."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_reminder",
            "description": "Schedule a wall-clock reminder or recurring alarm spoken aloud at the due time.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "What to remind the user about."},
                    "time_str": {"type": "string", "description": "Time such as '18:30', '07:30', 'in 20 minutes', 'tomorrow 08:00', or ISO timestamp."},
                    "repeat": {"type": "string", "description": "Optional: 'once' (default), 'daily', or 'weekdays'."},
                },
                "required": ["text", "time_str"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_reminders",
            "description": "List pending reminders and recurring alarms stored in PostgreSQL.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_reminder",
            "description": "Cancel a reminder or alarm by text keyword, numeric ID, or 'all'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Reminder keyword, ID, or 'all'."},
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_routine",
            "description": "Execute a multi-step smart-home and assistant routine (goodnight, focus, wakeup).",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Routine name: goodnight, focus, or wakeup."},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_transit_departures",
            "description": "Get live bus and train departures in Weingarten / Ravensburg (bodo / DB via efa-bw.de).",
            "parameters": {
                "type": "object",
                "properties": {
                    "stop": {"type": "string", "description": "Stop name (defaults to Weingarten Post)."},
                    "destination": {"type": "string", "description": "Optional destination filter (e.g. 'Ravensburg', 'Ulm')."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_daily_briefing",
            "description": "Get L.U.C.A.'s daily briefing: Weingarten weather, due reminders, today's agenda, open tasks, and recent Kinect visitors.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_recent_visitors",
            "description": "List recent people detected by Kinect v2 (timestamped visitor sighting log).",
            "parameters": {
                "type": "object",
                "properties": {
                    "hours": {"type": "integer", "description": "Lookback window in hours (default 24)."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_todo",
            "description": "Manage structured To-Do or shopping lists stored in PostgreSQL.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "One of: add, list, complete, delete, clear_done."},
                    "item": {"type": "string", "description": "Item text (or keyword/ID for complete/delete)."},
                    "list_name": {"type": "string", "description": "Optional list name such as 'shopping' or 'todo' (defaults to 'todo')."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_calendar_event",
            "description": "Add an event to L.U.C.A.'s calendar agenda.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Event title (e.g. 'Robotics Lab')."},
                    "start_str": {"type": "string", "description": "When the event starts (e.g. '14:00', 'tomorrow 10:00', '2026-12-02 10:00')."},
                    "location": {"type": "string", "description": "Optional room or location."},
                },
                "required": ["title", "start_str"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_agenda",
            "description": "Get scheduled calendar events and open tasks for today, tomorrow, or the week.",
            "parameters": {
                "type": "object",
                "properties": {
                    "day": {"type": "string", "description": "One of: today (default), tomorrow, week."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_unread_emails",
            "description": "Check unread Gmail inbox messages if Gmail IMAP credentials are configured.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Max unread messages to fetch (default 5)."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_room_mode",
            "description": "Set L.U.C.A.'s smart room mode (normal, away_watchdog, focus) and optional presence auto-light timeout.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "description": "One of: normal, away_watchdog, focus."},
                    "auto_light": {"type": "boolean", "description": "Optional: turn lights off when empty and on after sunset on entry."},
                    "idle_minutes": {"type": "integer", "description": "Optional empty-room timeout in minutes before auto-light turns off (default 15)."},
                },
                "required": ["mode"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "leave_guest_message",
            "description": "Record a spoken/typed guest message for the room owner in PostgreSQL.",
            "parameters": {
                "type": "object",
                "properties": {
                    "transcript": {"type": "string", "description": "Message left by the visitor."},
                    "visitor_name": {"type": "string", "description": "Optional visitor name (defaults to Unknown or visible face)."},
                },
                "required": ["transcript"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_guest_messages",
            "description": "Read guest messages left while away and optionally mark them as listened.",
            "parameters": {
                "type": "object",
                "properties": {
                    "clear": {"type": "boolean", "description": "If true, mark all messages as listened."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_lab_status",
            "description": "Get combined telemetry for Raspberry Pi 5 and desktop PC (AMBRO_PC).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pc_power",
            "description": "Wake up AMBRO_PC via Wake-on-LAN or put it to sleep.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "One of: wake, sleep."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "stash_item",
            "description": "Save, list, or delete quick URLs, Wi-Fi strings, or notes in L.U.C.A.'s stash.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "One of: add, list, delete."},
                    "title": {"type": "string", "description": "Short label for the stashed item."},
                    "content": {"type": "string", "description": "URL or text content to stash."},
                    "kind": {"type": "string", "description": "Optional kind: url, wifi, note."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "show_qr",
            "description": "Generate and display a scannable monochrome QR code on L.U.C.A.'s screen for any URL or text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "URL or text to encode as a QR code."},
                    "label": {"type": "string", "description": "Short display label (e.g. 'TAILNET URL', 'GUEST WIFI')."},
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "play_radio",
            "description": "Play a live radio or ambient audio stream in L.U.C.A.'s dashboard (or stop radio playback).",
            "parameters": {
                "type": "object",
                "properties": {
                    "station": {"type": "string", "description": "One of: swr3, dlf, lofi, stop."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_news_brief",
            "description": "Fetch a crisp live news digest from Tagesschau or arXiv Robotics RSS.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "description": "One of: general, robotics, germany."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_interpreter_mode",
            "description": "Enable or disable live two-way EN <-> DE interpreter translation mode.",
            "parameters": {
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean", "description": "True to turn interpreter mode on, false to turn off."},
                    "langs": {"type": "string", "description": "Optional language pair (default 'EN <-> DE')."},
                },
                "required": ["enabled"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_cameras",
            "description": "Stop, start, toggle, or check the status of the Kinect RGB/depth cameras (saves CPU; the microphone remains active).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "One of: stop, start, toggle, status."},
                },
                "required": ["action"],
            },
        },
    },
]

WMO_WEATHER_CODES = {
    0: "Clear",
    1: "Mainly Clear",
    2: "Partly Cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Rime Fog",
    51: "Light Drizzle",
    53: "Drizzle",
    55: "Dense Drizzle",
    61: "Light Rain",
    63: "Rain",
    65: "Heavy Rain",
    71: "Light Snow",
    73: "Snow",
    75: "Heavy Snow",
    80: "Showers",
    81: "Rain Showers",
    82: "Heavy Showers",
    85: "Snow Showers",
    95: "Thunderstorm",
    96: "Thunderstorm",
    99: "Severe Storm",
}


def _strip_think_tags(text: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    cleaned = re.sub(r"<think>.*$", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"<tool_call>.*?</tool_call>", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"<tool_call>.*$", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"<tool_code>.*?</tool_code>", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"<tool_code>.*$", "", cleaned, flags=re.DOTALL)
    return cleaned.strip()


def _clean_for_speech(text: str) -> str:
    cleaned = re.sub(r"[`*_#]+", "", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _pop_speech_batch(buf: str, is_first: bool):
    """Extract a natural speech batch from streaming text buffer, or return (None, buf)."""
    sent_min = 12 if is_first else 20
    clause_min = 30 if is_first else 90
    hard_limit = 85 if is_first else 130

    m = re.search(r"([.!?]+(?:\s+|$)|\n+)", buf)
    if m:
        candidate = buf[: m.end()].strip()
        if candidate and ("\n" in m.group(0) or len(candidate) >= sent_min):
            return candidate, buf[m.end() :]

    if len(buf) >= clause_min:
        for m in re.finditer(r"[,;:]+(?:\s+|$)", buf):
            candidate = buf[: m.end()].strip()
            if len(candidate) >= clause_min:
                return candidate, buf[m.end() :]

    if len(buf) >= hard_limit:
        cut = buf.rfind(" ", 0, hard_limit + 1)
        if cut >= 20:
            candidate = buf[:cut].strip()
            return candidate, buf[cut:].lstrip()

    return None, buf


class _ReusableHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class KinectAINode(Node):
    """Bridges Kinect v2 RGB/depth, PostgreSQL face/profile memory, and LM Studio over ROS 2 + HTTP."""

    def __init__(self):
        super().__init__("underbot_kinect_ai")

        self.lm_url = os.environ.get("LM_STUDIO_URL", "http://100.91.10.61:1234").rstrip("/")
        self.lm_model = os.environ.get("LM_STUDIO_MODEL", "qwen/qwen3.5-9b")
        self.tts_url = os.environ.get("TTS_URL", "http://100.91.10.61:8082").rstrip("/")
        self.default_voice = os.environ.get("DEFAULT_VOICE", "af_heart")
        self.stream_port = int(os.environ.get("AI_STREAM_PORT", "8083"))
        self.memory_config_path = Path(
            os.environ.get("MEMORY_CONFIG", str(PERCEPTION_DIR / ".private" / "robot.json"))
        )
        self.models_dir = PERCEPTION_DIR / "models"
        self.lm_max_tokens = int(os.environ.get("LM_MAX_TOKENS", "1024"))
        self.lm_timeout_s = float(os.environ.get("LM_TIMEOUT_S", "60"))

        self._lock = threading.Lock()
        self._face_lock = threading.Lock()
        self._history_lock = threading.Lock()
        self._dsn = None
        self._match_threshold = 0.5
        self._match_margin = 0.08
        self._gallery = []
        self._enrolled_people = []
        self._profiles_by_id = {}
        self._profiles_by_name = {}
        self._notes = []
        self._smart_devices = []
        self._v2_tables_ready = False
        self._last_sighting_logged = {}
        self._briefed_date = None
        self._room_mode = "normal"
        self._auto_light_presence = False
        self._auto_light_idle_min = 15
        self._last_presence_ts = time.monotonic()
        self._auto_light_turned_off = False
        self._watchdog_greeted = {}
        self._palm_frames = 0
        self._last_palm_stop_ts = 0.0
        self._interpreter_mode = False
        self._interpreter_langs = "EN <-> DE"
        self._db_connected = False
        self._db_error = None

        self._latest_jpeg = None
        self._latest_header = None
        self._latest_rgb_ts = 0.0
        self._rgb_seq = 0
        self._last_processed_seq = -1

        self._latest_depth = None
        self._latest_depth_ts = 0.0

        self._people_detected = []
        self._recent_sightings = {}
        self._last_world_state = {}
        self._last_weather = None
        self._last_weather_ts = 0.0
        self._history = deque(maxlen=12)
        self.pc_ssh_target = os.environ.get("LUCA_PC_SSH", "alena@100.91.10.61")
        self.ha_url = os.environ.get("HA_URL", "").rstrip("/")
        self.ha_token = os.environ.get("HA_TOKEN", "")
        self._events_lock = threading.Lock()
        self._events = deque(maxlen=64)
        self._event_seq = 0
        self._auto_greet = True
        self._greeted_at = {}

        self._face_engine = face.FaceEngine(self.models_dir)
        self._refresh_database()
        self._load_chat_history()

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

        self.sub_rgb = self.create_subscription(
            CompressedImage, "/camera/image_raw/compressed", self._on_rgb, sensor_qos
        )
        self.sub_depth = self.create_subscription(
            Image, "/camera/depth/image_raw", self._on_depth, sensor_qos
        )
        self.sub_ai_req = self.create_subscription(
            String, "/station/ai/request", self._on_ai_request, cmd_qos
        )
        self.sub_cmd = self.create_subscription(
            String, "/underbot/command", self._on_ai_request, cmd_qos
        )

        self.pub_annotated = self.create_publisher(
            CompressedImage, "/perception/kinect/annotated/compressed", sensor_qos
        )
        self.pub_world_state = self.create_publisher(
            String, "/station/ai/world_state", cmd_qos
        )
        self.pub_ai_resp = self.create_publisher(
            String, "/station/ai/response", cmd_qos
        )
        self.pub_legacy_resp = self.create_publisher(
            String, "/underbot/response", cmd_qos
        )

        self._req_queue: queue.Queue = queue.Queue(maxsize=8)
        self._worker = threading.Thread(target=self._worker_loop, daemon=True)
        self._worker.start()

        self._http_server = self._start_stream_server()

        self.create_timer(0.5, self._on_perception_timer)
        self.create_timer(1.0, self._on_world_state_timer)
        self.create_timer(1.0, self._on_background_tick)
        self.create_timer(60.0, self._refresh_database)

        self.get_logger().info(
            f"KinectAINode ready: lm={self.lm_url} model={self.lm_model} "
            f"stream=127.0.0.1:{self.stream_port} db_connected={self._db_connected} "
            f"faces={len(self._gallery)} people={len(self._enrolled_people)} notes={len(self._notes)} "
            f"smart_devices={len(self._smart_devices)}"
        )

    def _read_memory_config(self):
        cfg = json.loads(self.memory_config_path.read_text(encoding="utf-8-sig"))
        dsn = cfg.get("local_dsn") or cfg.get("dsn") or cfg.get("database_url")
        if not dsn:
            raise ValueError("No DSN key found in memory config")
        threshold = float(cfg.get("threshold", 0.5))
        margin = float(cfg.get("margin", 0.08))
        return dsn, threshold, margin

    def _ensure_v2_tables(self, dsn: str):
        if self._v2_tables_ready:
            return
        stmts = [
            "CREATE TABLE IF NOT EXISTS reminders ("
            "id SERIAL PRIMARY KEY, text TEXT NOT NULL, due_at TIMESTAMPTZ NOT NULL, "
            "repeat_rule TEXT NOT NULL DEFAULT 'once', routine_name TEXT NOT NULL DEFAULT '', "
            "fired BOOLEAN NOT NULL DEFAULT FALSE, created_at TIMESTAMPTZ NOT NULL DEFAULT now())",
            "CREATE TABLE IF NOT EXISTS routines ("
            "name TEXT PRIMARY KEY, steps_json TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())",
            "CREATE TABLE IF NOT EXISTS guest_messages ("
            "id SERIAL PRIMARY KEY, visitor_name TEXT NOT NULL DEFAULT 'Unknown', transcript TEXT NOT NULL, "
            "audio_path TEXT NOT NULL DEFAULT '', snapshot_path TEXT NOT NULL DEFAULT '', "
            "listened BOOLEAN NOT NULL DEFAULT FALSE, created_at TIMESTAMPTZ NOT NULL DEFAULT now())",
            "CREATE TABLE IF NOT EXISTS todo_items ("
            "id SERIAL PRIMARY KEY, list_name TEXT NOT NULL DEFAULT 'todo', item TEXT NOT NULL, "
            "done BOOLEAN NOT NULL DEFAULT FALSE, created_at TIMESTAMPTZ NOT NULL DEFAULT now())",
            "CREATE TABLE IF NOT EXISTS calendar_events ("
            "id SERIAL PRIMARY KEY, title TEXT NOT NULL, start_at TIMESTAMPTZ NOT NULL, end_at TIMESTAMPTZ, "
            "location TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT 'local', "
            "created_at TIMESTAMPTZ NOT NULL DEFAULT now())",
            "CREATE TABLE IF NOT EXISTS stash_items ("
            "id SERIAL PRIMARY KEY, title TEXT NOT NULL, content TEXT NOT NULL, "
            "kind TEXT NOT NULL DEFAULT 'url', created_at TIMESTAMPTZ NOT NULL DEFAULT now())",
            "CREATE TABLE IF NOT EXISTS visitor_sightings ("
            "id SERIAL PRIMARY KEY, person_id TEXT NOT NULL DEFAULT '', person_name TEXT NOT NULL, "
            "distance_m DOUBLE PRECISION, position TEXT NOT NULL DEFAULT '', "
            "seen_at TIMESTAMPTZ NOT NULL DEFAULT now())",
        ]
        default_routines = {
            "goodnight": json.dumps([
                {"tool": "smart_home_control", "args": {"device": "all", "action": "turn_off"}},
                {"tool": "close_webpage", "args": {}},
            ]),
            "focus": json.dumps([
                {"tool": "smart_home_control", "args": {"device": "all", "action": "set_color", "value": "warm"}},
                {"tool": "smart_home_control", "args": {"device": "all", "action": "set_brightness", "value": "50"}},
                {"tool": "set_timer", "args": {"duration_seconds": 1500, "label": "Focus"}},
            ]),
            "wakeup": json.dumps([
                {"tool": "smart_home_control", "args": {"device": "all", "action": "turn_on"}},
                {"tool": "smart_home_control", "args": {"device": "all", "action": "set_color", "value": "warm"}},
                {"tool": "smart_home_control", "args": {"device": "all", "action": "set_brightness", "value": "60"}},
                {"tool": "get_weather", "args": {"place": "Weingarten"}},
            ]),
        }
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=5000") as db:
            for s in stmts:
                db.execute(s)
            for rname, steps in default_routines.items():
                db.execute(
                    "INSERT INTO routines(name, steps_json) VALUES(%s, %s) ON CONFLICT(name) DO NOTHING",
                    (rname, steps),
                )
        self._v2_tables_ready = True

    def _refresh_database(self):
        try:
            dsn, threshold, margin = self._read_memory_config()
            self._ensure_v2_tables(dsn)
            with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=5000") as db:
                face_rows = db.execute(
                    "SELECT p.id, p.name, f.model, f.embedding "
                    "FROM faces f JOIN people p ON p.id = f.person_id "
                    "WHERE p.active = TRUE"
                ).fetchall()
                people_rows = db.execute(
                    "SELECT id, name FROM people WHERE active = TRUE ORDER BY name"
                ).fetchall()
                has_notes = db.execute("SELECT to_regclass('robot_notes')").fetchone()[0] is not None
                note_rows = (
                    db.execute("SELECT key, value FROM robot_notes ORDER BY key").fetchall()
                    if has_notes
                    else []
                )
                has_smart = db.execute("SELECT to_regclass('smart_devices')").fetchone()[0] is not None
                smart_rows = (
                    db.execute("SELECT name, device_type, endpoint, entity_id FROM smart_devices ORDER BY name").fetchall()
                    if has_smart
                    else []
                )

            gallery = [(str(pid), name, model, emb) for pid, name, model, emb in face_rows]
            enrolled = []
            profiles_by_id = {}
            profiles_by_name = {}
            for pid, name in people_rows:
                pid_str = str(pid)
                enrolled.append({"person_id": pid_str, "name": name})
                ctx = person_context.get_person_context(dsn, person_id=pid_str)
                if ctx.get("status") == "found":
                    profiles_by_id[pid_str] = ctx
                    profiles_by_name[name.casefold()] = ctx

            notes = [(k, v) for k, v in note_rows]
            smart_devices = [(n, dt, ep, eid or "") for n, dt, ep, eid in smart_rows]
            with self._lock:
                self._dsn = dsn
                self._match_threshold = threshold
                self._match_margin = margin
                self._gallery = gallery
                self._enrolled_people = enrolled
                self._profiles_by_id = profiles_by_id
                self._profiles_by_name = profiles_by_name
                self._notes = notes
                self._smart_devices = smart_devices
                self._db_connected = True
                self._db_error = None
        except Exception as exc:
            with self._lock:
                self._db_connected = False
                self._db_error = str(exc)
            self.get_logger().warning(f"Database refresh failed: {exc}")

    def _load_chat_history(self):
        with self._lock:
            dsn = self._dsn
        if not dsn:
            return
        try:
            with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=5000") as db:
                has_tbl = db.execute("SELECT to_regclass('chat_history')").fetchone()[0] is not None
                if not has_tbl:
                    return
                rows = db.execute(
                    "SELECT role, content FROM chat_history ORDER BY id DESC LIMIT 12"
                ).fetchall()
            rows.reverse()
            with self._history_lock:
                self._history.clear()
                for role, content in rows:
                    if role in ("user", "assistant") and content:
                        self._history.append((role, content))
            self.get_logger().info(f"Loaded {len(rows)} chat_history messages from PostgreSQL")
        except Exception as exc:
            self.get_logger().warning(f"Failed loading chat_history: {exc}")

    def _append_chat_history(self, user_text: str, assistant_text: str):
        with self._history_lock:
            self._history.append(("user", user_text))
            self._history.append(("assistant", assistant_text))
        with self._lock:
            dsn = self._dsn
        if not dsn:
            return
        try:
            with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=5000") as db:
                has_tbl = db.execute("SELECT to_regclass('chat_history')").fetchone()[0] is not None
                if not has_tbl:
                    return
                db.execute("INSERT INTO chat_history(role, content) VALUES('user', %s)", (user_text,))
                db.execute("INSERT INTO chat_history(role, content) VALUES('assistant', %s)", (assistant_text,))
                db.execute(
                    "DELETE FROM chat_history WHERE id NOT IN "
                    "(SELECT id FROM chat_history ORDER BY id DESC LIMIT 40)"
                )
        except Exception as exc:
            self.get_logger().warning(f"Failed saving chat_history: {exc}")

    def _on_rgb(self, msg: CompressedImage):
        with self._lock:
            self._latest_jpeg = bytes(msg.data)
            self._latest_header = msg.header
            self._latest_rgb_ts = time.monotonic()
            self._rgb_seq += 1

    def _on_depth(self, msg: Image):
        if msg.height <= 0 or msg.width <= 0:
            return
        try:
            arr = np.frombuffer(msg.data, dtype=np.uint16).reshape((msg.height, msg.width))
        except ValueError:
            return
        with self._lock:
            self._latest_depth = arr.copy()
            self._latest_depth_ts = time.monotonic()

    @staticmethod
    def _estimate_distance_m(depth_img, bbox, rgb_shape):
        if depth_img is None:
            return None
        rgb_h, rgb_w = rgb_shape[:2]
        dep_h, dep_w = depth_img.shape[:2]
        x, y, w, h = bbox
        sx = dep_w / float(rgb_w)
        sy = dep_h / float(rgb_h)
        cx = (x + 0.5 * w) * sx
        cy = (y + 0.5 * h) * sy
        half_w = max(2.0, 0.25 * w * sx)
        half_h = max(2.0, 0.25 * h * sy)

        x0 = max(0, int(round(cx - half_w)))
        x1 = min(dep_w, int(round(cx + half_w)))
        y0 = max(0, int(round(cy - half_h)))
        y1 = min(dep_h, int(round(cy + half_h)))
        if x1 <= x0 or y1 <= y0:
            return None

        patch = depth_img[y0:y1, x0:x1]
        valid = patch[(patch >= 200) & (patch <= 6000)]
        if valid.size == 0:
            return None
        return round(float(np.median(valid)) / 1000.0, 2)

    @staticmethod
    def _horizontal_position(bbox, img_w: int) -> str:
        cx = (bbox[0] + 0.5 * bbox[2]) / float(max(1, img_w))
        if cx < 0.38:
            return "left"
        if cx > 0.62:
            return "right"
        return "center"

    def _on_perception_timer(self):
        with self._lock:
            if self._latest_jpeg is None or self._rgb_seq == self._last_processed_seq:
                return
            jpeg_bytes = self._latest_jpeg
            header = self._latest_header
            self._last_processed_seq = self._rgb_seq
            depth_img = self._latest_depth if (time.monotonic() - self._latest_depth_ts) <= 3.0 else None
            gallery = list(self._gallery)
            threshold = self._match_threshold
            margin = self._match_margin

        arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
        bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if bgr is None:
            return

        detected = []
        annotated = bgr.copy()
        img_h, img_w = bgr.shape[:2]
        now = time.monotonic()

        try:
            with self._face_lock:
                features = self._face_engine.features(bgr)
        except Exception as exc:
            self.get_logger().warning(f"FaceEngine error: {exc}")
            features = []

        for bbox, vec in features:
            x, y, w, h = [int(round(v)) for v in bbox]
            matched = face.match(vec, gallery, threshold=threshold, margin=margin) if gallery else None
            dist_m = self._estimate_distance_m(depth_img, bbox, bgr.shape)
            pos = self._horizontal_position(bbox, img_w)

            if matched:
                name = matched["name"]
                person_id = matched["person_id"]
                sim = round(float(matched["similarity"]), 3)
                color = (40, 210, 60)
            else:
                name = "Unknown"
                person_id = None
                sim = None
                color = (0, 175, 255)

            detected.append({
                "name": name,
                "person_id": person_id,
                "similarity": sim,
                "distance_m": dist_m,
                "position": pos,
                "bbox": [x, y, w, h],
            })

            cv2.rectangle(annotated, (x, y), (x + w, y + h), color, 2)
            parts = [name]
            if dist_m is not None:
                parts.append(f"{dist_m:.2f}m")
            if sim is not None:
                parts.append(f"({sim:.2f})")
            label = " ".join(parts)
            ty = max(18, y - 8)
            cv2.rectangle(annotated, (x, ty - 16), (min(img_w - 1, x + len(label) * 9 + 8), ty + 4), color, -1)
            cv2.putText(annotated, label, (x + 4, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (15, 15, 15), 2)

        with self._lock:
            self._people_detected = detected
            for d in detected:
                pid = d.get("person_id")
                if pid:
                    self._recent_sightings[pid] = {
                        "name": d["name"],
                        "person_id": pid,
                        "similarity": d["similarity"],
                        "distance_m": d["distance_m"],
                        "position": d["position"],
                        "last_seen_ts": now,
                    }
            stale_ids = [pid for pid, rec in self._recent_sightings.items() if now - rec["last_seen_ts"] > 60.0]
            for pid in stale_ids:
                del self._recent_sightings[pid]

        if depth_img is not None:
            try:
                dh, dw = depth_img.shape[:2]
                roi = depth_img[int(dh * 0.2):int(dh * 0.8), int(dw * 0.2):int(dw * 0.8)]
                near_frac = float(np.mean((roi >= 220) & (roi <= 420))) if roi.size else 0.0
                if 0.04 <= near_frac <= 0.30:
                    self._palm_frames += 1
                    if self._palm_frames >= 3 and (now - self._last_palm_stop_ts) >= 4.0:
                        self._palm_frames = 0
                        self._last_palm_stop_ts = now
                        self._push_event("stop_audio", {"reason": "palm_gesture"})
                else:
                    self._palm_frames = 0
            except Exception:
                self._palm_frames = 0

        ok, enc = cv2.imencode(".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        if ok:
            out = CompressedImage()
            if header is not None:
                out.header = header
            out.format = "jpeg"
            out.data = enc.tobytes()
            if rclpy.ok():
                self.pub_annotated.publish(out)

    def _build_world_state(self) -> dict:
        now = time.monotonic()
        with self._lock:
            rgb_age = round(now - self._latest_rgb_ts, 2) if self._latest_rgb_ts > 0 else None
            depth_age = round(now - self._latest_depth_ts, 2) if self._latest_depth_ts > 0 else None
            fresh = rgb_age is not None and rgb_age <= 3.0

            live_detected = list(self._people_detected)
            live_pids = {d["person_id"] for d in live_detected if d.get("person_id")}

            effective_detected = list(live_detected)
            recently_seen = []
            for pid, rec in list(self._recent_sightings.items()):
                age = round(now - rec["last_seen_ts"], 1)
                if age > 60.0:
                    del self._recent_sightings[pid]
                    continue
                if age <= 5.0 and pid not in live_pids:
                    effective_detected.append({
                        "name": rec["name"],
                        "person_id": pid,
                        "similarity": rec["similarity"],
                        "distance_m": rec["distance_m"],
                        "position": rec["position"],
                        "age_s": age,
                    })
                elif age > 5.0:
                    recently_seen.append({
                        "name": rec["name"],
                        "person_id": pid,
                        "distance_m": rec["distance_m"],
                        "position": rec["position"],
                        "age_s": age,
                    })

            recently_seen.sort(key=lambda r: r["age_s"])
            state = {
                "source": "kinect_v2",
                "fresh": fresh,
                "frame_age_s": rgb_age,
                "depth_age_s": depth_age,
                "database_connected": self._db_connected,
                "database_error": self._db_error,
                "gallery_faces": len(self._gallery),
                "enrolled_people": [p["name"] for p in self._enrolled_people],
                "lm_studio_url": self.lm_url,
                "model": self.lm_model,
                "people_detected": effective_detected,
                "recently_seen": recently_seen,
                "notes_count": len(self._notes),
            }
            self._last_world_state = state
            return state

    def _on_world_state_timer(self):
        state = self._build_world_state()
        msg = String()
        msg.data = json.dumps(state, ensure_ascii=False)
        if rclpy.ok():
            self.pub_world_state.publish(msg)

    def _on_ai_request(self, msg: String):
        raw = (msg.data or "").strip()
        if not raw:
            return
        req_id = str(uuid.uuid4())[:8]
        prompt = raw
        if raw.startswith("{"):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    req_id = str(parsed.get("id") or req_id)
                    prompt = str(parsed.get("text") or parsed.get("prompt") or "").strip()
            except json.JSONDecodeError:
                pass
        if not prompt:
            return

        try:
            self._req_queue.put_nowait((req_id, prompt))
        except queue.Full:
            self._publish_response(req_id, False, "", [], 0.0, "AI request queue is full")

    def _resolve_active_person(self, dsn: str, name: str):
        clean = (name or "").strip()
        if not clean:
            return {"status": "not_found", "error": "Empty person name"}
        res = store.get_person_by_name(dsn, clean)
        if res["status"] == "found":
            return res
        if res["status"] == "ambiguous":
            return res
        with self._lock:
            enrolled = list(self._enrolled_people)
        needle = clean.casefold()
        matches = [p for p in enrolled if p["name"].casefold().split()[0] == needle]
        if len(matches) == 1:
            person = store.get_person_profile(dsn, matches[0]["person_id"])
            if person and person.get("active"):
                return {"status": "found", "person": person}
        if len(matches) > 1:
            return {"status": "ambiguous", "matches": matches}
        return {"status": "not_found"}

    @staticmethod
    def _clean_profile_args(args: dict) -> dict:
        fields = {}
        for key in store.PROFILE_FIELDS:
            if key not in args:
                continue
            val = args[key]
            if key == "interests" and isinstance(val, str):
                val = [x.strip() for x in val.split(",") if x.strip()]
            fields[key] = val
        return fields

    def _extract_single_live_face(self):
        with self._lock:
            age = (time.monotonic() - self._latest_rgb_ts) if self._latest_rgb_ts > 0 else 999.0
            jpeg = self._latest_jpeg
        if jpeg is None or age > 3.0:
            return None, "No fresh Kinect RGB frame available right now."
        bgr = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:
            return None, "Could not decode Kinect frame."
        with self._face_lock:
            feats = self._face_engine.features(bgr)
        if not feats:
            return None, "No clear face detected in the current Kinect frame."
        if len(feats) > 1:
            return None, f"Multiple faces ({len(feats)}) visible; please have only one person face the camera."
        return feats[0][1].tolist(), None

    def _execute_tool(self, fn_name: str, args: dict) -> dict:
        with self._lock:
            dsn = self._dsn
        if not dsn:
            dsn, _, _ = self._read_memory_config()

        try:
            if fn_name == "add_person":
                name = str(args.get("name") or "").strip()
                if not name:
                    return {"ok": False, "error": "Name is required"}
                existing = store.get_person_by_name(dsn, name)
                if existing["status"] == "found":
                    pid = existing["person"]["person_id"]
                elif existing["status"] == "ambiguous":
                    return {"ok": False, "error": f"Multiple active records match '{name}'"}
                else:
                    pid = store.enroll(dsn, name, [], face.MODEL)

                fields = self._clean_profile_args(args)
                if fields:
                    profile = store.upsert_person_profile(dsn, pid, **fields)
                else:
                    profile = store.get_person_profile(dsn, pid)

                face_enrolled = False
                face_msg = None
                if args.get("capture_face"):
                    vec, err = self._extract_single_live_face()
                    if err:
                        face_msg = err
                    else:
                        store.enroll(dsn, name, [vec], face.MODEL, person_id=pid)
                        face_enrolled = True

                self._refresh_database()
                return {
                    "ok": True,
                    "action": "add_person",
                    "person": profile,
                    "face_enrolled": face_enrolled,
                    "face_note": face_msg,
                }

            if fn_name == "update_person_profile":
                target = str(args.get("name") or "").strip()
                resolved = self._resolve_active_person(dsn, target)
                if resolved["status"] != "found":
                    return {"ok": False, "error": f"Person lookup failed ({resolved['status']}): {target}"}
                person = resolved["person"]
                pid = person["person_id"]

                new_name = str(args.get("new_name") or "").strip()
                if new_name:
                    with store.connect(dsn) as db:
                        db.execute("UPDATE people SET name=%s, updated_at=now() WHERE id=%s", (new_name, pid))

                fields = self._clean_profile_args(args)
                append_note = args.get("append_note")
                if isinstance(append_note, str) and append_note.strip():
                    existing_notes = (person.get("notes") or "").strip()
                    if "notes" in fields and isinstance(fields["notes"], str):
                        existing_notes = fields["notes"].strip()
                    fields["notes"] = f"{existing_notes}; {append_note.strip()}" if existing_notes else append_note.strip()

                if fields:
                    updated = store.upsert_person_profile(dsn, pid, **fields)
                elif new_name:
                    updated = store.get_person_profile(dsn, pid)
                else:
                    return {"ok": False, "error": "No fields supplied to update"}

                self._refresh_database()
                return {"ok": True, "action": "update_person_profile", "person": updated}

            if fn_name == "enroll_visible_face":
                name = str(args.get("name") or "").strip()
                if not name:
                    return {"ok": False, "error": "Name is required"}
                vec, err = self._extract_single_live_face()
                if err:
                    return {"ok": False, "error": err}
                resolved = self._resolve_active_person(dsn, name)
                if resolved["status"] == "found":
                    pid = resolved["person"]["person_id"]
                    canonical = resolved["person"]["name"]
                    store.enroll(dsn, canonical, [vec], face.MODEL, person_id=pid)
                elif resolved["status"] == "ambiguous":
                    return {"ok": False, "error": f"Ambiguous name '{name}'; specify full name"}
                else:
                    canonical = name
                    pid = store.enroll(dsn, canonical, [vec], face.MODEL)
                self._refresh_database()
                return {"ok": True, "action": "enroll_visible_face", "person_id": pid, "name": canonical}

            if fn_name == "delete_person":
                name = str(args.get("name") or "").strip()
                resolved = self._resolve_active_person(dsn, name)
                if resolved["status"] != "found":
                    return {"ok": False, "error": f"Person lookup failed ({resolved['status']}): {name}"}
                pid = resolved["person"]["person_id"]
                canonical = resolved["person"]["name"]
                store.revoke(dsn, pid)
                self._refresh_database()
                return {"ok": True, "action": "delete_person", "person_id": pid, "name": canonical}

            if fn_name == "save_note":
                key = str(args.get("key") or "").strip()
                val = str(args.get("value") or "").strip()
                if not key or not val:
                    return {"ok": False, "error": "Both key and value are required"}
                with store.connect(dsn) as db:
                    db.execute(
                        "INSERT INTO robot_notes(key, value) VALUES(%s, %s) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=now()",
                        (key, val),
                    )
                self._refresh_database()
                return {"ok": True, "action": "save_note", "key": key, "value": val}

            if fn_name == "delete_note":
                key = str(args.get("key") or "").strip()
                if not key:
                    return {"ok": False, "error": "Note key is required"}
                with store.connect(dsn) as db:
                    deleted = db.execute(
                        "DELETE FROM robot_notes WHERE lower(key)=lower(%s)", (key,)
                    ).rowcount
                self._refresh_database()
                return {"ok": True, "action": "delete_note", "key": key, "deleted": deleted}

            if fn_name == "get_weather":
                res = self._fetch_weather(str(args.get("place") or "Weingarten"))
                if res.get("ok"):
                    with self._lock:
                        self._last_weather = res
                        self._last_weather_ts = time.monotonic()
                return res

            if fn_name == "get_scene":
                ws = self._build_world_state()
                return {
                    "ok": True,
                    "action": "get_scene",
                    "camera_fresh": ws.get("fresh"),
                    "frame_age_s": ws.get("frame_age_s"),
                    "people_detected": ws.get("people_detected") or [],
                    "recently_seen": ws.get("recently_seen") or [],
                }

            if fn_name == "get_pi_status":
                return self._collect_pi_status()

            if fn_name == "run_pi_command":
                return self._run_pi_command(
                    str(args.get("command") or ""),
                    use_sudo=bool(args.get("use_sudo", False)),
                    timeout_s=args.get("timeout_s", 30),
                )

            if fn_name == "read_pi_file":
                return self._read_pi_file(
                    str(args.get("path") or ""),
                    max_bytes=args.get("max_bytes", 16000),
                )

            if fn_name == "write_pi_file":
                return self._write_pi_file(
                    str(args.get("path") or ""),
                    str(args.get("content") if args.get("content") is not None else ""),
                    append=bool(args.get("append", False)),
                    use_sudo=bool(args.get("use_sudo", False)),
                )

            if fn_name == "web_search":
                return self._web_search(
                    str(args.get("query") or ""),
                    show_page=bool(args.get("show_page", True)),
                )

            if fn_name == "fetch_webpage":
                return self._fetch_webpage(
                    str(args.get("url") or ""),
                    show_page=bool(args.get("show_page", True)),
                )

            if fn_name == "close_webpage":
                return {"ok": True, "action": "close_webpage"}

            if fn_name == "navigate_webpage":
                act = str(args.get("action") or "").strip().lower()
                allowed = ("scroll_down", "scroll_up", "scroll_top", "scroll_bottom", "back", "forward", "click")
                if act not in allowed:
                    return {"ok": False, "error": f"Unsupported action '{act}'. Allowed: {', '.join(allowed)}"}
                target = str(args.get("target") or "").strip()
                if act == "click" and not target:
                    return {"ok": False, "error": "Target link/button text is required for click"}
                return {"ok": True, "action": "navigate_webpage", "nav_action": act, "target": target}

            if fn_name == "set_timer":
                return self._set_timer(dsn, args.get("duration_seconds"), args.get("label"))

            if fn_name == "list_timers":
                return self._list_timers(dsn)

            if fn_name == "cancel_timer":
                return self._cancel_timer(dsn, str(args.get("target") or ""))

            if fn_name == "set_auto_greet":
                self._auto_greet = bool(args.get("enabled", True))
                return {"ok": True, "action": "set_auto_greet", "enabled": self._auto_greet}

            if fn_name == "control_pc":
                return self._control_pc(str(args.get("action") or ""), str(args.get("target") or ""))

            if fn_name == "add_smart_device":
                res = self._add_smart_device(
                    dsn,
                    str(args.get("name") or ""),
                    str(args.get("device_type") or ""),
                    str(args.get("endpoint") or ""),
                    str(args.get("entity_id") or ""),
                    str(args.get("token") or ""),
                )
                if res.get("ok"):
                    self._refresh_database()
                return res

            if fn_name == "discover_smart_devices":
                res = self._discover_smart_devices(dsn)
                if res.get("ok"):
                    self._refresh_database()
                return res

            if fn_name == "smart_home_control":
                return self._smart_home_control(
                    dsn,
                    str(args.get("device") or ""),
                    str(args.get("action") or ""),
                    str(args.get("value") or ""),
                )

            if fn_name == "find_nearby_places":
                return self._find_nearby_places(
                    str(args.get("query") or ""),
                    str(args.get("city") or ""),
                )

            if fn_name == "play_music":
                return self._play_music(str(args.get("query") or ""))

            if fn_name == "set_reminder":
                return self._set_reminder(
                    dsn,
                    str(args.get("text") or ""),
                    str(args.get("time_str") or ""),
                    str(args.get("repeat") or "once"),
                )

            if fn_name == "list_reminders":
                return self._list_reminders(dsn)

            if fn_name == "cancel_reminder":
                return self._cancel_reminder(dsn, str(args.get("target") or ""))

            if fn_name == "run_routine":
                return self._run_routine(dsn, str(args.get("name") or ""))

            if fn_name == "get_transit_departures":
                return self._get_transit_departures(
                    str(args.get("stop") or ""),
                    str(args.get("destination") or ""),
                )

            if fn_name == "get_daily_briefing":
                return self._get_daily_briefing(dsn)

            if fn_name == "get_recent_visitors":
                return self._get_recent_visitors(dsn, args.get("hours", 24))

            if fn_name == "manage_todo":
                return self._manage_todo(
                    dsn,
                    str(args.get("action") or ""),
                    str(args.get("item") or ""),
                    str(args.get("list_name") or "todo"),
                )

            if fn_name == "add_calendar_event":
                return self._add_calendar_event(
                    dsn,
                    str(args.get("title") or ""),
                    str(args.get("start_str") or ""),
                    str(args.get("location") or ""),
                )

            if fn_name == "get_agenda":
                return self._get_agenda(dsn, str(args.get("day") or "today"))

            if fn_name == "check_unread_emails":
                return self._check_unread_emails(args.get("limit", 5))

            if fn_name == "set_room_mode":
                return self._set_room_mode(
                    dsn,
                    str(args.get("mode") or "normal"),
                    auto_light=args.get("auto_light"),
                    idle_minutes=args.get("idle_minutes"),
                )

            if fn_name == "leave_guest_message":
                return self._leave_guest_message(
                    dsn,
                    str(args.get("transcript") or ""),
                    str(args.get("visitor_name") or ""),
                )

            if fn_name == "get_guest_messages":
                return self._get_guest_messages(dsn, clear=bool(args.get("clear", False)))

            if fn_name == "get_lab_status":
                return self._get_lab_status()

            if fn_name == "pc_power":
                return self._pc_power(str(args.get("action") or ""))

            if fn_name == "stash_item":
                return self._stash_item(
                    dsn,
                    str(args.get("action") or ""),
                    str(args.get("title") or ""),
                    str(args.get("content") or ""),
                    str(args.get("kind") or "url"),
                )

            if fn_name == "show_qr":
                return self._show_qr(str(args.get("content") or ""), str(args.get("label") or ""))

            if fn_name == "play_radio":
                return self._play_radio(str(args.get("station") or "swr3"))

            if fn_name == "get_news_brief":
                return self._get_news_brief(str(args.get("topic") or "general"))

            if fn_name == "set_interpreter_mode":
                return self._set_interpreter_mode(bool(args.get("enabled", True)), str(args.get("langs") or "EN <-> DE"))

            if fn_name == "control_cameras":
                return self._control_cameras(str(args.get("action") or "status"))

            return {"ok": False, "error": f"Unknown tool: {fn_name}"}
        except Exception as exc:
            self.get_logger().warning(f"Tool {fn_name} failed: {exc}")
            return {"ok": False, "error": str(exc)}

    def _push_event(self, ev_type: str, payload: dict):
        with self._events_lock:
            self._event_seq += 1
            ev = {"id": self._event_seq, "type": ev_type, "ts": time.time(), **payload}
            self._events.append(ev)
            return ev

    def _on_background_tick(self):
        # 1. Check due timers
        with self._lock:
            dsn = self._dsn
            auto_greet = self._auto_greet
            detected = list(self._people_detected)
        if dsn:
            try:
                with psycopg.connect(dsn, connect_timeout=2, options="-c statement_timeout=3000") as db:
                    has_tbl = db.execute("SELECT to_regclass('timers')").fetchone()[0] is not None
                    if has_tbl:
                        rows = db.execute(
                            "UPDATE timers SET fired=TRUE "
                            "WHERE fired=FALSE AND fire_at <= now() "
                            "RETURNING id, label"
                        ).fetchall()
                        for tid, label in rows:
                            clean_lbl = (label or "Timer").strip()
                            msg = f"{clean_lbl} timer finished." if clean_lbl.lower() != "timer" else "Your timer is done."
                            self._push_event("timer_fired", {"timer_id": tid, "label": clean_lbl, "text": msg})
                    has_rem = db.execute("SELECT to_regclass('reminders')").fetchone()[0] is not None
                    if has_rem:
                        due_rems = db.execute(
                            "SELECT id, text, due_at, repeat_rule FROM reminders "
                            "WHERE fired=FALSE AND due_at <= now() ORDER BY due_at"
                        ).fetchall()
                        berlin = ZoneInfo("Europe/Berlin")
                        for rid, rtext, due_at, repeat_rule in due_rems:
                            rep = (repeat_rule or "once").strip().lower()
                            if rep == "daily":
                                next_due = due_at + timedelta(days=1)
                                db.execute("UPDATE reminders SET due_at=%s WHERE id=%s", (next_due, rid))
                            elif rep == "weekdays":
                                local_due = due_at.astimezone(berlin)
                                next_due = local_due + timedelta(days=1)
                                while next_due.weekday() >= 5:
                                    next_due += timedelta(days=1)
                                db.execute("UPDATE reminders SET due_at=%s WHERE id=%s", (next_due, rid))
                            else:
                                db.execute("UPDATE reminders SET fired=TRUE WHERE id=%s", (rid,))
                            clean_r = (rtext or "Reminder").strip()
                            self._push_event(
                                "reminder_fired",
                                {
                                    "reminder_id": rid,
                                    "text": f"Reminder: {clean_r}",
                                    "label": clean_r,
                                },
                            )
            except Exception:
                pass

        # 2. Check presence auto-light, watchdog alerts, greetings & morning briefing
        now = time.monotonic()
        berlin_now = datetime.now(ZoneInfo("Europe/Berlin"))
        if detected:
            self._last_presence_ts = now
            if self._auto_light_presence and self._auto_light_turned_off and dsn:
                self._auto_light_turned_off = False
                if berlin_now.hour >= 17 or berlin_now.hour < 7:
                    try:
                        self._smart_home_control(dsn, "all", "turn_on")
                    except Exception:
                        pass
            if self._room_mode == "away_watchdog":
                d0 = detected[0]
                vname = d0.get("name") or "visitor"
                if (now - self._watchdog_greeted.get(vname, -9999.0)) >= 120.0:
                    self._watchdog_greeted[vname] = now
                    with self._lock:
                        jpeg_snap = self._latest_jpeg
                    if jpeg_snap:
                        try:
                            snap_dir = Path("/home/underbot/underbot_ai/snapshots")
                            snap_dir.mkdir(parents=True, exist_ok=True)
                            (snap_dir / f"visitor_{int(time.time())}.jpg").write_bytes(jpeg_snap)
                        except Exception:
                            pass
                    greet_name = vname.split()[0] if vname != "Unknown" else "there"
                    self._push_event(
                        "watchdog_alert",
                        {
                            "visitor": vname,
                            "text": f"Hi {greet_name}, Athul is away right now. You can leave a message with me.",
                        },
                    )
        elif self._auto_light_presence and not self._auto_light_turned_off and dsn:
            if (now - self._last_presence_ts) >= max(60.0, float(self._auto_light_idle_min) * 60.0):
                self._auto_light_turned_off = True
                try:
                    self._smart_home_control(dsn, "all", "turn_off")
                except Exception:
                    pass

        if detected:
            today_date = berlin_now.date()
            for d in detected:
                pname = d.get("name") or "Unknown"
                pid = d.get("person_id") or ""
                sim = d.get("similarity") or 0.0
                if dsn and (pid or pname == "Unknown"):
                    key_s = pid or "Unknown"
                    if (now - self._last_sighting_logged.get(key_s, -9999.0)) >= 300.0:
                        self._last_sighting_logged[key_s] = now
                        try:
                            with psycopg.connect(dsn, connect_timeout=2, options="-c statement_timeout=2500") as db:
                                db.execute(
                                    "INSERT INTO visitor_sightings(person_id, person_name, distance_m, position) "
                                    "VALUES(%s, %s, %s, %s)",
                                    (str(pid), pname, d.get("distance_m"), d.get("position") or ""),
                                )
                        except Exception:
                            pass
                if not pid or sim < 0.55:
                    continue
                first = pname.split()[0]
                if 5 <= berlin_now.hour < 12 and self._briefed_date != today_date and dsn:
                    self._briefed_date = today_date
                    self._greeted_at[pid] = now
                    try:
                        b = self._get_daily_briefing(dsn)
                        temp = (b.get("weather") or {}).get("temp_c")
                        due_cnt = b.get("due_count", 0)
                        w_txt = f"It's {round(temp)} degrees in Weingarten. " if temp is not None else ""
                        self._push_event(
                            "briefing",
                            {
                                "name": pname,
                                "temp_c": temp,
                                "due_count": due_cnt,
                                "last_seen": pname,
                                "greeting": f"GOOD MORNING, {first.upper()}",
                                "text": f"Good morning, {first}. {w_txt}You have {due_cnt} open items today.",
                            },
                        )
                    except Exception:
                        pass
                    continue
                if auto_greet:
                    last_g = self._greeted_at.get(pid, -9999.0)
                    if (now - last_g) >= 600.0:
                        self._greeted_at[pid] = now
                        self._push_event(
                            "greeting",
                            {
                                "name": pname,
                                "distance_m": d.get("distance_m"),
                                "position": d.get("position"),
                                "text": f"Welcome back, {first}.",
                            },
                        )

    @staticmethod
    def _set_timer(dsn: str, duration_seconds, label: str = None) -> dict:
        try:
            dur = int(duration_seconds)
        except Exception:
            return {"ok": False, "error": "duration_seconds must be an integer"}
        if dur < 1 or dur > 86400:
            return {"ok": False, "error": "duration_seconds must be between 1 and 86400"}
        clean_lbl = (str(label or "Timer").strip() or "Timer")[:80]
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            row = db.execute(
                "INSERT INTO timers(label, fire_at, duration_s) "
                "VALUES(%s, now() + make_interval(secs => %s), %s) "
                "RETURNING id, extract(epoch from fire_at)*1000",
                (clean_lbl, float(dur), dur),
            ).fetchone()
        return {
            "ok": True,
            "action": "set_timer",
            "id": row[0],
            "label": clean_lbl,
            "duration_s": dur,
            "fire_at_ms": int(round(float(row[1]))),
        }

    @staticmethod
    def _list_timers(dsn: str) -> dict:
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            rows = db.execute(
                "SELECT id, label, duration_s, GREATEST(0, extract(epoch from (fire_at - now()))) "
                "FROM timers WHERE fired=FALSE AND fire_at > now() ORDER BY fire_at"
            ).fetchall()
        items = [
            {"id": r[0], "label": r[1], "duration_s": r[2], "remaining_s": round(float(r[3]), 1)}
            for r in rows
        ]
        return {"ok": True, "action": "list_timers", "timers": items}

    @staticmethod
    def _cancel_timer(dsn: str, target: str = "") -> dict:
        t = (target or "").strip()
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            if t.lower() == "all":
                cnt = db.execute("UPDATE timers SET fired=TRUE WHERE fired=FALSE").rowcount
            elif t:
                cnt = db.execute(
                    "UPDATE timers SET fired=TRUE WHERE fired=FALSE AND lower(label) LIKE lower(%s)",
                    (f"%{t}%",),
                ).rowcount
            else:
                cnt = db.execute(
                    "UPDATE timers SET fired=TRUE WHERE id = ("
                    "SELECT id FROM timers WHERE fired=FALSE ORDER BY fire_at DESC LIMIT 1)"
                ).rowcount
            rem = db.execute("SELECT count(*) FROM timers WHERE fired=FALSE AND fire_at > now()").fetchone()[0]
        return {"ok": True, "action": "cancel_timer", "cancelled": cnt, "remaining_active": rem}

    @staticmethod
    def _parse_reminder_time(time_str: str):
        tz = ZoneInfo("Europe/Berlin")
        now_local = datetime.now(tz)
        raw = (time_str or "").strip()
        low = raw.lower()
        m_in = re.match(r"^in\s+(\d+(?:\.\d+)?)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours)\b", low)
        if m_in:
            qty = float(m_in.group(1))
            unit = m_in.group(2)[0]
            delta = timedelta(seconds=qty) if unit == "s" else (timedelta(hours=qty) if unit == "h" else timedelta(minutes=qty))
            return now_local + delta

        tomorrow = "tomorrow" in low
        cleaned = re.sub(r"\b(today|tomorrow|at|around|on)\b", " ", low).strip()
        m_hhmm = re.search(r"(\d{1,2}):(\d{2})\s*(am|pm)?", cleaned)
        if m_hhmm:
            hh, mm = int(m_hhmm.group(1)), int(m_hhmm.group(2))
            ampm = m_hhmm.group(3)
            if ampm == "pm" and hh < 12:
                hh += 12
            elif ampm == "am" and hh == 12:
                hh = 0
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                target = now_local.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if tomorrow or target <= now_local:
                    target += timedelta(days=1)
                return target

        try:
            iso = raw.replace("Z", "+00:00")
            dt = datetime.fromisoformat(iso)
            return dt if dt.tzinfo else dt.replace(tzinfo=tz)
        except Exception:
            return None

    def _set_reminder(self, dsn: str, text: str, time_str: str, repeat: str = "once") -> dict:
        clean_txt = (text or "").strip()[:160]
        if not clean_txt:
            return {"ok": False, "error": "Reminder text is required"}
        due = self._parse_reminder_time(time_str)
        if due is None:
            return {"ok": False, "error": f"Could not parse reminder time '{time_str}'. Use e.g. '18:30', '07:30', 'in 20 minutes', or 'tomorrow 08:00'."}
        rep = (repeat or "once").strip().lower()
        if rep not in ("once", "daily", "weekdays"):
            rep = "once"
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            row = db.execute(
                "INSERT INTO reminders(text, due_at, repeat_rule) VALUES(%s, %s, %s) RETURNING id",
                (clean_txt, due, rep),
            ).fetchone()
        due_local = due.astimezone(ZoneInfo("Europe/Berlin"))
        return {
            "ok": True,
            "action": "set_reminder",
            "id": row[0],
            "text": clean_txt,
            "time": due_local.strftime("%H:%M"),
            "due_local": due_local.strftime("%Y-%m-%d %H:%M"),
            "repeat": rep,
        }

    @staticmethod
    def _list_reminders(dsn: str) -> dict:
        berlin = ZoneInfo("Europe/Berlin")
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            rows = db.execute(
                "SELECT id, text, due_at, repeat_rule FROM reminders WHERE fired=FALSE ORDER BY due_at"
            ).fetchall()
        items = []
        for rid, txt, due_at, rep in rows:
            dl = due_at.astimezone(berlin)
            items.append({
                "id": rid,
                "text": txt,
                "time": dl.strftime("%H:%M"),
                "due_local": dl.strftime("%Y-%m-%d %H:%M"),
                "repeat": rep,
            })
        return {"ok": True, "action": "list_reminders", "reminders": items}

    @staticmethod
    def _cancel_reminder(dsn: str, target: str = "") -> dict:
        t = (target or "").strip()
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            if t.lower() == "all":
                cnt = db.execute("UPDATE reminders SET fired=TRUE WHERE fired=FALSE").rowcount
            elif t.isdigit():
                cnt = db.execute("UPDATE reminders SET fired=TRUE WHERE fired=FALSE AND id=%s", (int(t),)).rowcount
            elif t:
                cnt = db.execute(
                    "UPDATE reminders SET fired=TRUE WHERE fired=FALSE AND lower(text) LIKE lower(%s)",
                    (f"%{t}%",),
                ).rowcount
            else:
                cnt = 0
            rem = db.execute("SELECT count(*) FROM reminders WHERE fired=FALSE").fetchone()[0]
        return {"ok": True, "action": "cancel_reminder", "cancelled": cnt, "remaining": rem}

    def _run_routine(self, dsn: str, name: str) -> dict:
        key = re.sub(r"\b(routine|mode|the)\b", "", (name or "").strip().lower()).strip()
        if not key:
            return {"ok": False, "error": "Routine name is required (goodnight, focus, wakeup)"}
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            row = db.execute("SELECT name, steps_json FROM routines WHERE lower(name)=lower(%s)", (key,)).fetchone()
            if not row:
                avail = [r[0] for r in db.execute("SELECT name FROM routines ORDER BY name").fetchall()]
                return {"ok": False, "error": f"Routine '{name}' not found. Available: {', '.join(avail)}"}
        steps = json.loads(row[1])
        executed = []
        for st in steps:
            tool_name = st.get("tool") or ""
            tool_args = st.get("args") or {}
            res = self._execute_tool(tool_name, tool_args)
            executed.append({"tool": tool_name, "result": res})
        return {"ok": True, "action": "run_routine", "routine": row[0], "steps_run": executed}

    @classmethod
    def _get_transit_departures(cls, stop: str = "", destination: str = "") -> dict:
        q_stop = (stop or "").strip()
        dest_filter = (destination or "").strip().lower()
        stop_id = "de:08436:8010"
        stop_name = "Weingarten (Württ), Weingarten Post"

        if q_stop and "weingarten post" not in q_stop.lower():
            sf_query = q_stop
            if "weingarten" in sf_query.lower() and not any(k in sf_query.lower() for k in ("württ", "baden")):
                sf_query = sf_query + " Württ"
            sf_url = (
                "https://www.efa-bw.de/nvbw/XML_STOPFINDER_REQUEST?outputFormat=rapidJSON&type_sf=any&name_sf="
                + urllib.parse.quote(sf_query)
            )
            with urllib.request.urlopen(sf_url, timeout=8.0) as resp:
                sf = json.loads(resp.read().decode("utf-8", errors="replace"))
            stops = [l for l in (sf.get("locations") or []) if l.get("type") == "stop"]
            if not stops:
                return {"ok": False, "error": f"Transit stop not found: '{q_stop}'"}
            stop_id = stops[0]["id"]
            stop_name = stops[0].get("name") or q_stop

        dm_url = (
            "https://www.efa-bw.de/nvbw/XML_DM_REQUEST?outputFormat=rapidJSON&mode=direct"
            "&type_dm=any&useRealtime=1&limit=12&name_dm=" + urllib.parse.quote(stop_id)
        )
        with urllib.request.urlopen(dm_url, timeout=8.0) as resp:
            dm = json.loads(resp.read().decode("utf-8", errors="replace"))

        berlin = ZoneInfo("Europe/Berlin")
        now_utc = datetime.now(timezone.utc)
        parsed = []
        for ev in dm.get("stopEvents") or []:
            tr = ev.get("transportation") or {}
            line = str(tr.get("disassembledName") or tr.get("number") or tr.get("name") or "?").strip()
            dest = str((tr.get("destination") or {}).get("name") or "").strip()
            pl_raw = ev.get("departureTimePlanned")
            est_raw = ev.get("departureTimeEstimated")
            if not pl_raw:
                continue
            try:
                pl_dt = datetime.fromisoformat(pl_raw.replace("Z", "+00:00"))
                est_dt = datetime.fromisoformat(est_raw.replace("Z", "+00:00")) if est_raw else pl_dt
            except Exception:
                continue
            delay_min = max(0, int(round((est_dt - pl_dt).total_seconds() / 60.0)))
            in_min = max(0, int(round((est_dt - now_utc).total_seconds() / 60.0)))
            parsed.append({
                "line": line,
                "destination": dest,
                "planned_local": pl_dt.astimezone(berlin).strftime("%H:%M"),
                "estimated_local": est_dt.astimezone(berlin).strftime("%H:%M"),
                "in_minutes": in_min,
                "delay_min": delay_min,
            })

        if dest_filter:
            filtered = [d for d in parsed if dest_filter in d["destination"].lower()]
            if filtered:
                parsed = filtered

        if not parsed:
            return {"ok": False, "stop": stop_name, "error": f"No upcoming departures found at {stop_name}"}
        return {"ok": True, "action": "get_transit_departures", "stop": stop_name, "departures": parsed[:6]}

    @staticmethod
    def _load_google_config() -> dict:
        gpath = PERCEPTION_DIR / ".private" / "google.json"
        if not gpath.exists():
            return {}
        try:
            return json.loads(gpath.read_text(encoding="utf-8-sig"))
        except Exception:
            return {}

    def _get_daily_briefing(self, dsn: str) -> dict:
        berlin = ZoneInfo("Europe/Berlin")
        now_local = datetime.now(berlin)
        start_day = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        end_day = start_day + timedelta(days=1)

        with self._lock:
            cached_w = self._last_weather if (self._last_weather and (time.monotonic() - self._last_weather_ts) <= 300.0) else None
        try:
            wres = cached_w or self._fetch_weather("Weingarten")
        except Exception:
            wres = {}

        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            rem_rows = db.execute("SELECT text, due_at FROM reminders WHERE fired=FALSE ORDER BY due_at LIMIT 5").fetchall()
            ev_rows = db.execute(
                "SELECT title, start_at, location FROM calendar_events "
                "WHERE start_at >= %s AND start_at < %s ORDER BY start_at",
                (start_day, end_day),
            ).fetchall()
            todo_rows = db.execute("SELECT list_name, item FROM todo_items WHERE done=FALSE ORDER BY id DESC LIMIT 10").fetchall()
            vis_rows = db.execute(
                "SELECT person_name, seen_at FROM visitor_sightings ORDER BY seen_at DESC LIMIT 3"
            ).fetchall()

        last_seen = "NONE"
        if vis_rows:
            vname, vts = vis_rows[0]
            last_seen = f"{vname.split()[0].upper()} · {vts.astimezone(berlin).strftime('%H:%M')}"

        return {
            "ok": True,
            "action": "get_daily_briefing",
            "weather": {
                "temp_c": wres.get("temp_c"),
                "condition": wres.get("condition"),
            },
            "reminders": [{"text": t, "time": d.astimezone(berlin).strftime("%H:%M")} for t, d in rem_rows],
            "events_today": [{"title": t, "time": s.astimezone(berlin).strftime("%H:%M"), "location": loc} for t, s, loc in ev_rows],
            "open_todos": [{"list": l, "item": it} for l, it in todo_rows],
            "due_count": len(rem_rows) + len(ev_rows) + len(todo_rows),
            "last_seen": last_seen,
        }

    @staticmethod
    def _get_recent_visitors(dsn: str, hours=24) -> dict:
        try:
            hrs = max(1, min(168, int(hours or 24)))
        except Exception:
            hrs = 24
        berlin = ZoneInfo("Europe/Berlin")
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            rows = db.execute(
                "SELECT person_name, distance_m, position, seen_at FROM visitor_sightings "
                "WHERE seen_at >= now() - make_interval(hours => %s) ORDER BY seen_at DESC LIMIT 12",
                (hrs,),
            ).fetchall()
        visitors = [
            {
                "name": name,
                "distance_m": round(float(dist), 2) if dist is not None else None,
                "position": pos,
                "time_local": ts.astimezone(berlin).strftime("%Y-%m-%d %H:%M"),
            }
            for name, dist, pos, ts in rows
        ]
        last_seen = "NONE"
        if rows:
            last_seen = f"{rows[0][0].split()[0].upper()} · {rows[0][3].astimezone(berlin).strftime('%H:%M')}"
        return {
            "ok": True,
            "action": "get_recent_visitors",
            "hours": hrs,
            "visitors": visitors,
            "last_seen": last_seen,
        }

    @staticmethod
    def _manage_todo(dsn: str, action: str, item: str = "", list_name: str = "todo") -> dict:
        act = (action or "").strip().lower()
        lname = (list_name or "todo").strip().lower() or "todo"
        itxt = (item or "").strip()[:160]
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            if act == "add":
                if not itxt:
                    return {"ok": False, "error": "Item text is required"}
                row = db.execute(
                    "INSERT INTO todo_items(list_name, item) VALUES(%s, %s) RETURNING id",
                    (lname, itxt),
                ).fetchone()
                msg_info = {"added_id": row[0], "item": itxt, "list_name": lname}
            elif act == "complete":
                if itxt.isdigit():
                    cnt = db.execute("UPDATE todo_items SET done=TRUE WHERE id=%s", (int(itxt),)).rowcount
                else:
                    cnt = db.execute(
                        "UPDATE todo_items SET done=TRUE WHERE done=FALSE AND lower(item) LIKE lower(%s)",
                        (f"%{itxt}%",),
                    ).rowcount
                msg_info = {"completed": cnt}
            elif act == "delete":
                if itxt.isdigit():
                    cnt = db.execute("DELETE FROM todo_items WHERE id=%s", (int(itxt),)).rowcount
                else:
                    cnt = db.execute("DELETE FROM todo_items WHERE lower(item) LIKE lower(%s)", (f"%{itxt}%",)).rowcount
                msg_info = {"deleted": cnt}
            elif act == "clear_done":
                cnt = db.execute("DELETE FROM todo_items WHERE done=TRUE").rowcount
                msg_info = {"cleared": cnt}
            elif act == "list":
                msg_info = {}
            else:
                return {"ok": False, "error": f"Unsupported manage_todo action '{action}'"}

            rows = db.execute(
                "SELECT id, list_name, item, done FROM todo_items WHERE done=FALSE ORDER BY id"
            ).fetchall()
        items = [{"id": r[0], "list": r[1], "item": r[2], "done": r[3]} for r in rows]
        return {"ok": True, "action": "manage_todo", **msg_info, "open_items": items}

    def _add_calendar_event(self, dsn: str, title: str, start_str: str, location: str = "") -> dict:
        clean_title = (title or "").strip()[:160]
        if not clean_title:
            return {"ok": False, "error": "Event title is required"}
        dt = self._parse_reminder_time(start_str)
        if dt is None:
            try:
                dt = datetime.fromisoformat(start_str.strip()).replace(tzinfo=ZoneInfo("Europe/Berlin"))
            except Exception:
                return {"ok": False, "error": f"Could not parse event start '{start_str}'"}
        loc = (location or "").strip()[:120]
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            row = db.execute(
                "INSERT INTO calendar_events(title, start_at, location) VALUES(%s, %s, %s) RETURNING id",
                (clean_title, dt, loc),
            ).fetchone()
        dl = dt.astimezone(ZoneInfo("Europe/Berlin"))
        return {
            "ok": True,
            "action": "add_calendar_event",
            "id": row[0],
            "title": clean_title,
            "start_local": dl.strftime("%Y-%m-%d %H:%M"),
            "time": dl.strftime("%H:%M"),
            "location": loc,
        }

    def _get_agenda(self, dsn: str, day: str = "today") -> dict:
        berlin = ZoneInfo("Europe/Berlin")
        now_local = datetime.now(berlin)
        d_key = (day or "today").strip().lower()
        start = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        if d_key == "tomorrow":
            start += timedelta(days=1)
            end = start + timedelta(days=1)
        elif d_key == "week":
            end = start + timedelta(days=7)
        else:
            d_key = "today"
            end = start + timedelta(days=1)

        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            ev_rows = db.execute(
                "SELECT id, title, start_at, location FROM calendar_events "
                "WHERE start_at >= %s AND start_at < %s ORDER BY start_at",
                (start, end),
            ).fetchall()
            todo_rows = db.execute("SELECT list_name, item FROM todo_items WHERE done=FALSE ORDER BY id").fetchall()

        events = [
            {
                "id": r[0],
                "title": r[1],
                "time": r[2].astimezone(berlin).strftime("%H:%M"),
                "date_local": r[2].astimezone(berlin).strftime("%Y-%m-%d %H:%M"),
                "location": r[3],
            }
            for r in ev_rows
        ]
        todos = [{"list": l, "item": it} for l, it in todo_rows]
        return {
            "ok": True,
            "action": "get_agenda",
            "day": d_key,
            "events": events,
            "open_todos": todos,
        }

    def _check_unread_emails(self, limit=5) -> dict:
        cfg = self._load_google_config()
        addr = str(cfg.get("gmail_email") or "").strip()
        app_pw = str(cfg.get("gmail_app_password") or "").strip()
        if not addr or not app_pw:
            return {
                "ok": True,
                "action": "check_unread_emails",
                "configured": False,
                "message": "Gmail IMAP credentials are not configured in /home/underbot/UnderBot/perception/.private/google.json.",
                "unread": [],
            }
        try:
            n = max(1, min(15, int(limit or 5)))
        except Exception:
            n = 5
        mail = imaplib.IMAP4_SSL("imap.gmail.com", 993)
        try:
            mail.login(addr, app_pw)
            mail.select("INBOX", readonly=True)
            _, data = mail.search(None, "UNSEEN")
            ids = (data[0] or b"").split()
            unread = []
            for mid in reversed(ids[-n:]):
                _, msg_data = mail.fetch(mid, "(RFC822.HEADER)")
                raw = msg_data[0][1]
                msg = email.message_from_bytes(raw)
                subj_parts = decode_header(msg.get("Subject") or "(No Subject)")
                subj = "".join(
                    (b.decode(enc or "utf-8", errors="replace") if isinstance(b, bytes) else b)
                    for b, enc in subj_parts
                )
                unread.append({"from": msg.get("From") or "", "subject": subj[:140]})
            return {"ok": True, "action": "check_unread_emails", "configured": True, "unread_count": len(ids), "unread": unread}
        finally:
            try:
                mail.logout()
            except Exception:
                pass

    def _set_room_mode(self, dsn: str, mode: str, auto_light=None, idle_minutes=None) -> dict:
        m = (mode or "normal").strip().lower()
        if m in ("watchdog", "away", "armed", "away_watchdog"):
            m = "away_watchdog"
        elif m in ("focus",):
            m = "focus"
        else:
            m = "normal"
        self._room_mode = m
        if auto_light is not None:
            self._auto_light_presence = bool(auto_light)
        if idle_minutes is not None:
            try:
                self._auto_light_idle_min = max(1, min(180, int(idle_minutes)))
            except Exception:
                pass
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            guest_cnt = db.execute("SELECT count(*) FROM guest_messages WHERE listened=FALSE").fetchone()[0]
        return {
            "ok": True,
            "action": "set_room_mode",
            "mode": self._room_mode,
            "armed": self._room_mode == "away_watchdog",
            "auto_light": self._auto_light_presence,
            "idle_minutes": self._auto_light_idle_min,
            "guest_count": guest_cnt,
        }

    def _leave_guest_message(self, dsn: str, transcript: str, visitor_name: str = "") -> dict:
        msg = (transcript or "").strip()[:500]
        if not msg:
            return {"ok": False, "error": "Message transcript is required"}
        vname = (visitor_name or "").strip()
        if not vname:
            with self._lock:
                det = list(self._people_detected)
            known = [d["name"] for d in det if d.get("name") and d["name"] != "Unknown"]
            vname = known[0] if known else "Unknown"
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            row = db.execute(
                "INSERT INTO guest_messages(visitor_name, transcript) VALUES(%s, %s) RETURNING id",
                (vname[:80], msg),
            ).fetchone()
            guest_cnt = db.execute("SELECT count(*) FROM guest_messages WHERE listened=FALSE").fetchone()[0]
        return {
            "ok": True,
            "action": "leave_guest_message",
            "id": row[0],
            "visitor_name": vname,
            "transcript": msg,
            "mode": self._room_mode,
            "armed": self._room_mode == "away_watchdog",
            "auto_light": self._auto_light_presence,
            "idle_minutes": self._auto_light_idle_min,
            "guest_count": guest_cnt,
        }

    def _get_guest_messages(self, dsn: str, clear: bool = False) -> dict:
        berlin = ZoneInfo("Europe/Berlin")
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            rows = db.execute(
                "SELECT id, visitor_name, transcript, listened, created_at "
                "FROM guest_messages ORDER BY created_at DESC LIMIT 10"
            ).fetchall()
            if clear:
                db.execute("UPDATE guest_messages SET listened=TRUE WHERE listened=FALSE")
        items = [
            {
                "id": r[0],
                "visitor": r[1],
                "transcript": r[2],
                "listened": True if clear else r[3],
                "time_local": r[4].astimezone(berlin).strftime("%Y-%m-%d %H:%M"),
            }
            for r in rows
        ]
        unlistened = 0 if clear else sum(1 for r in rows if not r[3])
        return {
            "ok": True,
            "action": "get_guest_messages",
            "messages": items,
            "mode": self._room_mode,
            "armed": self._room_mode == "away_watchdog",
            "auto_light": self._auto_light_presence,
            "idle_minutes": self._auto_light_idle_min,
            "guest_count": unlistened,
        }

    def _get_lab_status(self) -> dict:
        pi = self._collect_pi_status()
        try:
            pc = self._control_pc("status")
        except Exception as exc:
            pc = {"ok": False, "error": str(exc)}
        pc_online = bool(pc.get("ok"))
        return {
            "ok": True,
            "action": "get_lab_status",
            "pi": pi,
            "pc_online": pc_online,
            "pc": pc,
        }

    def _pc_power(self, action: str) -> dict:
        act = (action or "").strip().lower()
        if act == "wake":
            wol_path = PERCEPTION_DIR / ".private" / "pc_wol.json"
            if not wol_path.exists():
                return {"ok": False, "error": "pc_wol.json not found on Pi"}
            cfg = json.loads(wol_path.read_text(encoding="utf-8-sig"))
            mac_hex = re.sub(r"[^0-9A-Fa-f]", "", str(cfg.get("mac") or ""))
            if len(mac_hex) != 12:
                return {"ok": False, "error": "Invalid MAC address in pc_wol.json"}
            pkt = b"\xff" * 6 + bytes.fromhex(mac_hex) * 16
            bcast = str(cfg.get("broadcast") or "192.168.0.255").strip()
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                for target_ip in (bcast, "255.255.255.255"):
                    s.sendto(pkt, (target_ip, 9))
            return {"ok": True, "action": "pc_power", "power_action": "wake", "mac": cfg.get("mac")}
        if act == "sleep":
            res = self._control_pc("run_command", "rundll32.exe powrprof.dll,SetSuspendState 0,1,0")
            res["action"] = "pc_power"
            res["power_action"] = "sleep"
            return res
        return {"ok": False, "error": "action must be 'wake' or 'sleep'"}

    @staticmethod
    def _camera_is_active() -> bool:
        try:
            cp = subprocess.run(
                ["systemctl", "is-active", "--quiet", "underbot-kinect2.service"],
                capture_output=True,
                timeout=3,
            )
            return cp.returncode == 0
        except Exception:
            return False

    def _control_cameras(self, action: str) -> dict:
        act = (action or "").strip().lower()
        if act in ("stop", "off", "disable"):
            cmd = "stop"
        elif act in ("start", "on", "enable"):
            cmd = "start"
        elif act == "toggle":
            cmd = "stop" if self._camera_is_active() else "start"
        elif act == "status":
            active = self._camera_is_active()
            return {
                "ok": True,
                "action": "control_cameras",
                "camera_active": active,
                "message": "Cameras are active" if active else "Cameras are stopped (mic still active)",
            }
        else:
            return {"ok": False, "error": f"Unknown camera action '{action}'"}

        cp = subprocess.run(
            ["sudo", "-n", "systemctl", cmd, "underbot-kinect2.service"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if cp.returncode != 0:
            err = (cp.stderr or cp.stdout or f"systemctl {cmd} failed").strip()
            return {"ok": False, "action": "control_cameras", "camera_active": self._camera_is_active(), "error": err}

        if cmd == "stop":
            with self._lock:
                self._latest_jpeg = None
                self._latest_depth = None
                self._people_detected = []

        active = self._camera_is_active()
        return {
            "ok": True,
            "action": "control_cameras",
            "camera_active": active,
            "message": "Cameras stopped (mic still active)" if not active else "Cameras started",
        }

    @staticmethod
    def _stash_item(dsn: str, action: str, title: str = "", content: str = "", kind: str = "url") -> dict:
        act = (action or "").strip().lower()
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            if act == "add":
                c = (content or "").strip()
                if not c:
                    return {"ok": False, "error": "Content is required"}
                t = (title or c)[:100]
                k = (kind or "url").strip().lower()
                row = db.execute(
                    "INSERT INTO stash_items(title, content, kind) VALUES(%s, %s, %s) RETURNING id",
                    (t, c[:1000], k),
                ).fetchone()
                meta = {"added_id": row[0], "title": t}
            elif act == "delete":
                t = (title or content or "").strip()
                if t.isdigit():
                    cnt = db.execute("DELETE FROM stash_items WHERE id=%s", (int(t),)).rowcount
                else:
                    cnt = db.execute("DELETE FROM stash_items WHERE lower(title) LIKE lower(%s)", (f"%{t}%",)).rowcount
                meta = {"deleted": cnt}
            elif act == "list":
                meta = {}
            else:
                return {"ok": False, "error": f"Unsupported stash_item action '{action}'"}
            rows = db.execute("SELECT id, title, content, kind FROM stash_items ORDER BY id DESC LIMIT 12").fetchall()
        return {
            "ok": True,
            "action": "stash_item",
            **meta,
            "items": [{"id": r[0], "title": r[1], "content": r[2], "kind": r[3]} for r in rows],
        }

    @staticmethod
    def _show_qr(content: str, label: str = "") -> dict:
        import segno

        txt = (content or "").strip()
        if not txt:
            return {"ok": False, "error": "QR content is required"}
        qr = segno.make(txt, error="m")
        rows = ["".join("1" if cell else "0" for cell in row) for row in qr.matrix]
        lbl = (label or ("TAILNET URL" if "tail65fa66" in txt else txt[:24])).strip().upper()
        return {
            "ok": True,
            "action": "show_qr",
            "label": lbl,
            "content": txt,
            "matrix": rows,
        }

    @staticmethod
    def _play_radio(station: str = "swr3") -> dict:
        st_in = (station or "swr3").strip().lower()
        if st_in in ("stop", "off", "pause", "close"):
            return {"ok": True, "action": "play_radio", "playing": False, "station": "STOPPED", "url": "", "sub": "RADIO OFF"}
        stations = {
            "swr3": ("SWR3", "https://liveradio.swr.de/sw282p3/swr3/play.mp3", "98.4 FM · LIVE"),
            "dlf": ("DLF", "https://st01.sslstream.dlf.de/dlf/01/128/mp3/stream.mp3", "DEUTSCHLANDFUNK · LIVE"),
            "deutschlandfunk": ("DLF", "https://st01.sslstream.dlf.de/dlf/01/128/mp3/stream.mp3", "DEUTSCHLANDFUNK · LIVE"),
            "lofi": ("LOFI", "https://ice2.somafm.com/groovesalad-128-mp3", "SOMAFM GROOVE SALAD"),
        }
        chosen = None
        for k, val in stations.items():
            if k in st_in:
                chosen = val
                break
        if chosen is None:
            chosen = stations["swr3"]
        name, url, sub = chosen
        return {"ok": True, "action": "play_radio", "playing": True, "station": name, "url": url, "sub": sub}

    @classmethod
    def _get_news_brief(cls, topic: str = "general") -> dict:
        t = (topic or "general").strip().lower()
        if any(k in t for k in ("robot", "arxiv", "tech", "ai", "science")):
            url = "https://rss.arxiv.org/rss/cs.RO"
            source = "arXiv Robotics"
        else:
            url = "https://www.tagesschau.de/infoservices/alle-meldungen-100~rss2.xml"
            source = "Tagesschau"
        req = urllib.request.Request(url, headers={"User-Agent": "LUCA-Robot/1.0"})
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            raw = resp.read(3_000_000)
        root = ET.fromstring(raw)
        items = []
        for it in root.findall(".//item")[:5]:
            title = html.unescape(re.sub(r"\s+", " ", it.findtext("title") or "")).strip()
            desc = html.unescape(re.sub(r"<[^>]+>", " ", it.findtext("description") or "")).strip()
            desc = re.sub(r"\s+", " ", desc)[:180]
            if title:
                items.append({"title": title, "summary": desc})
        return {"ok": True, "action": "get_news_brief", "source": source, "topic": t, "headlines": items}

    def _set_interpreter_mode(self, enabled: bool, langs: str = "EN <-> DE") -> dict:
        self._interpreter_mode = bool(enabled)
        if langs:
            self._interpreter_langs = langs.strip()[:30]
        return {
            "ok": True,
            "action": "set_interpreter_mode",
            "enabled": self._interpreter_mode,
            "langs": self._interpreter_langs,
        }

    def _control_pc(self, action: str, target: str = "") -> dict:
        act = (action or "").strip().lower()
        allowed = (
            "status", "media_play_pause", "media_next", "media_prev",
            "volume_up", "volume_down", "volume_mute", "open_url", "launch_app", "run_command",
        )
        if act not in allowed:
            return {"ok": False, "error": f"Unknown PC action '{act}'. Allowed: {', '.join(allowed)}"}
        ps_cmd = (
            "powershell -NoProfile -ExecutionPolicy Bypass -File "
            f"C:/Users/alena/luca-server/pc_control.ps1 -Action {act}"
        )
        if target:
            b64_ps = base64.b64encode(
                f"& 'C:/Users/alena/luca-server/pc_control.ps1' -Action '{act}' -Target '{target.replace(chr(39), chr(39)*2)}'".encode("utf-16-le")
            ).decode("ascii")
            remote_cmd = f"powershell -NoProfile -EncodedCommand {b64_ps}"
        else:
            remote_cmd = ps_cmd
        proc = subprocess.run(
            ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "StrictHostKeyChecking=accept-new", self.pc_ssh_target, remote_cmd],
            capture_output=True,
            text=True,
            timeout=15,
        )
        out = (proc.stdout or "").strip()
        if proc.returncode != 0:
            return {"ok": False, "error": (proc.stderr or out or f"SSH exited {proc.returncode}")[:500]}
        for line in reversed(out.splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    parsed = json.loads(line)
                    parsed["action"] = "control_pc"
                    parsed["pc_action"] = act
                    return parsed
                except Exception:
                    pass
        return {"ok": True, "action": "control_pc", "pc_action": act, "output": out[:1000]}

    @staticmethod
    def _load_tapo_credentials():
        user = os.environ.get("KASA_USERNAME", "").strip()
        pw = os.environ.get("KASA_PASSWORD", "").strip()
        if user and pw:
            return user, pw
        tapo_path = PERCEPTION_DIR / ".private" / "tapo.json"
        if tapo_path.exists():
            try:
                cfg = json.loads(tapo_path.read_text(encoding="utf-8-sig"))
                u = str(cfg.get("username") or cfg.get("email") or "").strip()
                p = str(cfg.get("password") or "").strip()
                if u and p:
                    return u, p
            except Exception:
                pass
        return "", ""

    @classmethod
    def _discover_smart_devices(cls, dsn: str) -> dict:
        import kasa

        user, pw = cls._load_tapo_credentials()
        creds = kasa.Credentials(user, pw) if (user and pw) else None

        async def _scan():
            devs = await kasa.Discover.discover(target="192.168.0.255", credentials=creds, discovery_timeout=3)
            if not devs:
                devs = await kasa.Discover.discover(credentials=creds, discovery_timeout=3)
            found = []
            for ip, dev in devs.items():
                try:
                    await dev.update()
                except Exception:
                    pass
                alias = getattr(dev, "alias", None)
                model = getattr(dev, "model", None) or "Tapo/Kasa"
                mac = (getattr(dev, "mac", None) or "").strip().upper()
                name = (alias or f"{model}_{ip.split('.')[-1]}").strip().lower()
                found.append({
                    "name": name,
                    "alias": alias,
                    "model": model,
                    "ip": ip,
                    "mac": mac,
                    "is_on": getattr(dev, "is_on", None),
                })
                try:
                    await dev.disconnect()
                except Exception:
                    pass
            return found

        found = asyncio.run(_scan())
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            for item in found:
                eid_val = f"mac:{item['mac']}" if item.get("mac") else ""
                db.execute(
                    "INSERT INTO smart_devices(name, device_type, endpoint, entity_id, token, updated_at) "
                    "VALUES(%s, 'tapo', %s, %s, '', now()) "
                    "ON CONFLICT(name) DO UPDATE SET device_type='tapo', endpoint=excluded.endpoint, "
                    "entity_id=CASE WHEN smart_devices.entity_id='' OR lower(left(smart_devices.entity_id, 4))='mac:' "
                    "THEN excluded.entity_id ELSE smart_devices.entity_id END, "
                    "updated_at=now()",
                    (item["name"], item["ip"], eid_val),
                )
        return {
            "ok": True,
            "action": "discover_smart_devices",
            "found": found,
            "tapo_credentials_configured": bool(creds),
        }

    @staticmethod
    def _norm_mac(mac_str: str) -> str:
        return re.sub(r"[^0-9A-F]", "", (mac_str or "").upper())

    @classmethod
    def _resolve_tapo_creds(cls, row_user: str = "", row_pw: str = ""):
        import kasa

        if "@" in (row_user or "") and row_pw:
            return kasa.Credentials(row_user, row_pw)
        user, pw = cls._load_tapo_credentials()
        return kasa.Credentials(user, pw) if (user and pw) else None

    @classmethod
    def _rediscover_tapo_ip(cls, target_mac: str = "", alias_hint: str = "", row_user: str = "", row_pw: str = "") -> tuple:
        import kasa

        creds = cls._resolve_tapo_creds(row_user, row_pw)
        want_mac = cls._norm_mac(target_mac)
        stop_words = {"light", "lights", "lamp", "bulb", "smart", "switch", "plug", "the", "my", "our"}
        hint_clean = (alias_hint or "").strip().lower()
        hint_tokens = set(re.findall(r"[a-z0-9]+", hint_clean)) - stop_words

        async def _scan():
            devs = await kasa.Discover.discover(target="192.168.0.255", credentials=creds, discovery_timeout=3)
            if not devs:
                devs = await kasa.Discover.discover(credentials=creds, discovery_timeout=3)
            found = []
            for ip, dev in devs.items():
                try:
                    await dev.update()
                except Exception:
                    pass
                mac = (getattr(dev, "mac", None) or "").strip().upper()
                alias = (getattr(dev, "alias", None) or "").strip()
                found.append((ip, mac, alias))
                try:
                    await dev.disconnect()
                except Exception:
                    pass
            return found

        try:
            candidates = asyncio.run(_scan())
        except Exception:
            return "", ""

        if not candidates:
            return "", ""
        if want_mac:
            for ip, mac, _alias in candidates:
                if cls._norm_mac(mac) == want_mac:
                    return ip, mac
        if hint_clean:
            for ip, mac, alias in candidates:
                al = alias.lower()
                if al and (al == hint_clean or hint_clean in al or al in hint_clean):
                    return ip, mac
        if hint_tokens:
            for ip, mac, alias in candidates:
                al_tokens = set(re.findall(r"[a-z0-9]+", alias.lower())) - stop_words
                if al_tokens & hint_tokens:
                    return ip, mac
        if len(candidates) == 1:
            return candidates[0][0], candidates[0][1]
        return "", ""

    @classmethod
    def _kasa_control(cls, endpoint_ip: str, action: str, value: str = "", row_user: str = "", row_pw: str = "") -> dict:
        import kasa

        ip = re.sub(r"^https?://", "", (endpoint_ip or "").strip()).split("/", 1)[0]
        creds = cls._resolve_tapo_creds(row_user, row_pw)

        color_hsv = {
            "red": (0, 100, 100),
            "orange": (28, 100, 100),
            "yellow": (55, 100, 100),
            "green": (120, 100, 100),
            "cyan": (180, 100, 100),
            "blue": (230, 100, 100),
            "purple": (275, 95, 100),
            "violet": (275, 95, 100),
            "magenta": (300, 95, 100),
            "pink": (325, 85, 100),
        }

        async def _run_once():
            dev = await kasa.Discover.discover_single(ip, credentials=creds, timeout=4)
            try:
                await dev.update()
                light = dev.modules.get(kasa.Module.Light) or dev.modules.get("Light") if hasattr(dev, "modules") else None
                mac = (getattr(dev, "mac", None) or "").strip().upper() or None

                def _state_dict(extra=None):
                    bri = getattr(light, "brightness", None) if light else getattr(dev, "brightness", None)
                    hsv_val = getattr(light, "hsv", None) if light else None
                    ct_val = getattr(light, "color_temp", None) if light else None
                    supports_color = bool(light and hasattr(light, "has_feature") and light.has_feature("hsv"))
                    out = {
                        "ok": True,
                        "action": "smart_home_control",
                        "ip": ip,
                        "mac": mac,
                        "alias": dev.alias,
                        "model": dev.model,
                        "is_on": dev.is_on,
                        "brightness": bri,
                        "hsv": [int(hsv_val.hue), int(hsv_val.saturation), int(hsv_val.value)] if hsv_val is not None else None,
                        "color_temp": ct_val,
                        "supports_color": supports_color,
                    }
                    if extra:
                        out.update(extra)
                    return out

                if action == "status":
                    return _state_dict()
                if action == "turn_on":
                    await dev.turn_on()
                elif action == "turn_off":
                    await dev.turn_off()
                elif action == "toggle":
                    if dev.is_on:
                        await dev.turn_off()
                    else:
                        await dev.turn_on()
                elif action == "set_brightness":
                    bri = max(1, min(100, int(float(value or "50"))))
                    if not dev.is_on:
                        await dev.turn_on()
                    if light and hasattr(light, "set_brightness"):
                        await light.set_brightness(bri)
                    else:
                        await dev.set_brightness(bri)
                elif action == "set_color":
                    c = (value or "").strip().lower()
                    if not dev.is_on:
                        await dev.turn_on()
                    if c == "warm":
                        await (light.set_color_temp(2700) if light else dev.set_color_temp(2700))
                    elif c == "cool":
                        await (light.set_color_temp(6000) if light else dev.set_color_temp(6000))
                    elif c == "white":
                        await (light.set_color_temp(4000) if light else dev.set_color_temp(4000))
                    elif c in color_hsv:
                        h, s, v = color_hsv[c]
                        await (light.set_hsv(h, s, v) if light else dev.set_hsv(h, s, v))
                    else:
                        return {"ok": False, "error": f"Unknown color '{value}'"}
                else:
                    return {"ok": False, "error": f"Unsupported Tapo/Kasa action '{action}'"}
                await dev.update()
                return _state_dict({"color": (value or "").strip().lower()} if action == "set_color" else None)
            finally:
                try:
                    await dev.disconnect()
                except Exception:
                    pass

        async def _run():
            last_exc = None
            for attempt in range(2):
                try:
                    return await _run_once()
                except Exception as exc:
                    last_exc = exc
                    msg_l = str(exc).lower()
                    if "auth" in msg_l or "credential" in msg_l:
                        raise
                    if attempt == 0:
                        await asyncio.sleep(0.35)
            raise last_exc

        try:
            return asyncio.run(_run())
        except Exception as exc:
            msg = str(exc)
            if "auth" in msg.lower() or "credential" in msg.lower() or not creds:
                return {
                    "ok": False,
                    "error": f"Tapo device at {ip} requires TP-Link account credentials in /home/underbot/UnderBot/perception/.private/tapo.json ({exc})",
                }
            return {"ok": False, "error": f"Tapo/Kasa error at {ip}: {exc}"}

    @staticmethod
    def _persist_tapo_endpoint(dsn: str, dname: str, new_ip: str = "", new_mac: str = "", cur_eid: str = ""):
        if not dsn or not dname:
            return
        try:
            clean_eid = (cur_eid or "").strip()
            mac_eid = f"mac:{new_mac.strip().upper()}" if new_mac else ""
            save_eid = mac_eid if (mac_eid and (not clean_eid or clean_eid.lower().startswith("mac:"))) else clean_eid
            with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
                if new_ip:
                    db.execute(
                        "UPDATE smart_devices SET endpoint=%s, entity_id=%s, updated_at=now() WHERE name=%s",
                        (new_ip, save_eid, dname),
                    )
                elif save_eid != clean_eid:
                    db.execute(
                        "UPDATE smart_devices SET entity_id=%s, updated_at=now() WHERE name=%s",
                        (save_eid, dname),
                    )
        except Exception:
            pass

    @staticmethod
    def _add_smart_device(dsn: str, name: str, device_type: str, endpoint: str, entity_id: str = "", token: str = "") -> dict:
        clean_name = (name or "").strip().lower()
        dtype = (device_type or "").strip().lower()
        ep = (endpoint or "").strip().rstrip("/")
        if not clean_name or dtype not in ("tapo", "kasa", "home_assistant", "shelly", "tasmota", "wled", "hue", "webhook") or not ep:
            return {"ok": False, "error": "Provide name, device_type (tapo/kasa/home_assistant/shelly/tasmota/wled/hue/webhook), and IP or URL"}
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            db.execute(
                "INSERT INTO smart_devices(name, device_type, endpoint, entity_id, token, updated_at) "
                "VALUES(%s, %s, %s, %s, %s, now()) "
                "ON CONFLICT(name) DO UPDATE SET device_type=excluded.device_type, endpoint=excluded.endpoint, "
                "entity_id=excluded.entity_id, token=excluded.token, updated_at=now()",
                (clean_name, dtype, ep, (entity_id or "").strip(), (token or "").strip()),
            )
        return {"ok": True, "action": "add_smart_device", "name": clean_name, "device_type": dtype, "endpoint": ep, "entity_id": entity_id}

    def _dispatch_smart_device(self, row: tuple, act: str, value: str = "", dsn: str = "") -> dict:
        dname, dtype, ep, eid, tok = row
        if dtype in ("tapo", "kasa"):
            eid_str = (eid or "").strip()
            stored_mac = eid_str[4:].strip() if eid_str.lower().startswith("mac:") else ""
            res = self._kasa_control(ep, act, value, row_user=eid_str, row_pw=tok or "")
            if res.get("ok"):
                if res.get("mac") and not eid_str:
                    self._persist_tapo_endpoint(dsn, dname, new_mac=res["mac"], cur_eid=eid_str)
                res.setdefault("device", dname)
                return res

            err_l = (res.get("error") or "").lower()
            is_logic_or_creds_err = (
                "credentials" in err_l
                or "unknown color" in err_l
                or "unsupported tapo/kasa action" in err_l
            )
            if not is_logic_or_creds_err:
                new_ip, new_mac = self._rediscover_tapo_ip(
                    target_mac=stored_mac,
                    alias_hint=dname,
                    row_user=eid_str,
                    row_pw=tok or "",
                )
                if new_ip and new_ip != re.sub(r"^https?://", "", (ep or "").strip()).split("/", 1)[0]:
                    res2 = self._kasa_control(new_ip, act, value, row_user=eid_str, row_pw=tok or "")
                    if res2.get("ok"):
                        self._persist_tapo_endpoint(
                            dsn,
                            dname,
                            new_ip=new_ip,
                            new_mac=new_mac or res2.get("mac") or "",
                            cur_eid=eid_str,
                        )
                        res2["rediscovered_ip"] = new_ip
                        res2["previous_ip"] = ep
                        res = res2
                    elif res2.get("error"):
                        res = res2
            res.setdefault("device", dname)
            return res
        if dtype == "home_assistant":
            entity = eid or dname
            domain = entity.split(".", 1)[0] if "." in entity else "homeassistant"
            svc = {"turn_on": "turn_on", "turn_off": "turn_off", "toggle": "toggle", "set_brightness": "turn_on"}.get(act, act)
            body = {"entity_id": entity}
            if act == "set_brightness" and value:
                try:
                    body["brightness_pct"] = max(0, min(100, int(float(value))))
                except Exception:
                    pass
            req = urllib.request.Request(
                f"{ep}/api/services/{domain}/{svc}",
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok or self.ha_token}"},
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                return {"ok": True, "action": "smart_home_control", "device": dname, "status": resp.status}
        if dtype == "shelly":
            turn = {"turn_on": "on", "turn_off": "off", "toggle": "toggle"}.get(act, "toggle")
            with urllib.request.urlopen(f"{ep}/relay/0?turn={turn}", timeout=5) as resp:
                return {"ok": True, "action": "smart_home_control", "device": dname, "status": resp.status, "response": resp.read().decode("utf-8", errors="ignore")[:300]}
        if dtype == "tasmota":
            cmnd = {"turn_on": "Power%20On", "turn_off": "Power%20Off", "toggle": "Power%20Toggle"}.get(act, "Power%20Toggle")
            with urllib.request.urlopen(f"{ep}/cm?cmnd={cmnd}", timeout=5) as resp:
                return {"ok": True, "action": "smart_home_control", "device": dname, "status": resp.status, "response": resp.read().decode("utf-8", errors="ignore")[:300]}
        if dtype == "wled":
            payload = {"on": act != "turn_off"}
            if act == "toggle":
                payload = {"on": "t"}
            if value:
                try:
                    payload["bri"] = max(0, min(255, int(float(value) * 2.55)))
                except Exception:
                    pass
            req = urllib.request.Request(f"{ep}/json/state", data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                return {"ok": True, "action": "smart_home_control", "device": dname, "status": resp.status}
        if dtype == "hue":
            payload = {"on": act != "turn_off"}
            if value:
                try:
                    payload["bri"] = max(1, min(254, int(float(value) * 2.54)))
                except Exception:
                    pass
            req = urllib.request.Request(ep, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="PUT")
            with urllib.request.urlopen(req, timeout=5) as resp:
                return {"ok": True, "action": "smart_home_control", "device": dname, "status": resp.status}
        req = urllib.request.Request(
            ep,
            data=json.dumps({"device": dname, "action": act, "value": value}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            return {"ok": True, "action": "smart_home_control", "device": dname, "status": resp.status}

    def _smart_home_control(self, dsn: str, device: str, action: str, value: str = "") -> dict:
        act = (action or "").strip().lower()
        dev_key = re.sub(r"^(?:the|my|our|a|an)\s+", "", (device or "").strip().lower())
        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=4000") as db:
            has_tbl = db.execute("SELECT to_regclass('smart_devices')").fetchone()[0] is not None
            rows = db.execute("SELECT name, device_type, endpoint, entity_id, token FROM smart_devices ORDER BY name").fetchall() if has_tbl else []
        if act == "list_devices":
            return {
                "ok": True,
                "action": "smart_home_control",
                "devices": [{"name": r[0], "device_type": r[1], "endpoint": r[2], "entity_id": r[3]} for r in rows],
                "home_assistant_configured": bool(self.ha_url and self.ha_token),
            }

        generic_keys = {"", "all", "all lights", "lights", "light", "lamp", "bulb", "smart light", "smart lights", "room light", "room lights"}
        targets = []
        if rows and dev_key in generic_keys:
            targets = list(rows)
        else:
            for r in rows:
                r_name = (r[0] or "").lower()
                r_ep = (r[2] or "").lower()
                r_eid = (r[3] or "").lower()
                if dev_key in (r_name, r_ep, r_eid) or (dev_key and (dev_key in r_name or r_name in dev_key)):
                    targets = [r]
                    break
            if not targets and dev_key:
                stop = {"light", "lights", "lamp", "bulb", "smart", "switch", "plug"}
                q_tokens = set(re.findall(r"[a-z0-9]+", dev_key)) - stop
                for r in rows:
                    r_tokens = set(re.findall(r"[a-z0-9]+", (r[0] or "").lower())) - stop
                    if q_tokens and (q_tokens & r_tokens):
                        targets = [r]
                        break

        if not targets:
            if self.ha_url and self.ha_token and "." in dev_key:
                targets = [(dev_key, "home_assistant", self.ha_url, dev_key, self.ha_token)]
            else:
                return {
                    "ok": False,
                    "error": f"Smart device '{device}' not found in PostgreSQL smart_devices. Register it first with add_smart_device (or set HA_URL/HA_TOKEN).",
                    "registered_devices": [r[0] for r in rows],
                }

        if len(targets) == 1:
            return self._dispatch_smart_device(targets[0], act, value, dsn=dsn)
        results = [self._dispatch_smart_device(r, act, value, dsn=dsn) for r in targets]
        return {"ok": all(r.get("ok") for r in results), "action": "smart_home_control", "results": results}

    @staticmethod
    def _weather_ui_payload(wres: dict) -> dict:
        return {
            "place": wres.get("place"),
            "temp_c": wres.get("temp_c"),
            "condition": wres.get("condition"),
            "weather_code": wres.get("weather_code"),
            "humidity": wres.get("humidity"),
            "wind_kmh": wres.get("wind_kmh"),
            "high_c": wres.get("high_c"),
            "low_c": wres.get("low_c"),
        }

    @staticmethod
    def _strip_html_text(raw_html: str, max_chars: int = 5000):
        title_m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, flags=re.IGNORECASE | re.DOTALL)
        title = html.unescape(re.sub(r"\s+", " ", title_m.group(1))).strip() if title_m else ""
        cleaned = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", raw_html, flags=re.IGNORECASE | re.DOTALL)
        cleaned = re.sub(r"<[^>]+>", " ", cleaned)
        cleaned = html.unescape(cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return title, cleaned[:max_chars]

    @classmethod
    def _web_search(cls, query: str, show_page: bool = True) -> dict:
        q = (query or "").strip()
        if not q:
            return {"ok": False, "error": "Query is required"}
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            )
        }
        results = []
        try:
            rss_url = "https://www.bing.com/search?format=rss&q=" + urllib.parse.quote(q)
            req = urllib.request.Request(rss_url, headers=headers)
            with urllib.request.urlopen(req, timeout=8.0) as resp:
                raw_xml = resp.read(250_000)
            root = ET.fromstring(raw_xml)
            for item in root.findall(".//item")[:5]:
                title = html.unescape((item.findtext("title") or "").strip())
                link = (item.findtext("link") or "").strip()
                desc = html.unescape(re.sub(r"<[^>]+>", "", item.findtext("description") or "")).strip()
                if link.startswith(("http://", "https://")):
                    results.append({"title": title or link, "url": link, "snippet": desc[:300]})
        except Exception:
            results = []

        if not results:
            try:
                wiki_url = (
                    "https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch="
                    + urllib.parse.quote(q)
                    + "&srlimit=5&format=json"
                )
                req = urllib.request.Request(wiki_url, headers=headers)
                with urllib.request.urlopen(req, timeout=8.0) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                for hit in (data.get("query") or {}).get("search") or []:
                    title = str(hit.get("title") or "").strip()
                    snip = html.unescape(re.sub(r"<[^>]+>", "", str(hit.get("snippet") or ""))).strip()
                    if title:
                        wiki_page = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
                        results.append({"title": title, "url": wiki_page, "snippet": snip[:300]})
            except Exception as exc:
                return {"ok": False, "error": f"Web search failed: {exc}"}

        if not results:
            return {"ok": False, "error": f"No web results found for: {q}"}
        return {
            "ok": True,
            "action": "web_search",
            "query": q,
            "show_page": show_page,
            "results": results,
        }

    @classmethod
    def _fetch_webpage(cls, url_str: str, show_page: bool = True) -> dict:
        u = (url_str or "").strip()
        if not u:
            return {"ok": False, "error": "URL is required"}
        if not u.startswith(("http://", "https://")):
            u = "https://" + u
        parsed = urllib.parse.urlparse(u)
        host = (parsed.hostname or "").lower()
        if host in ("localhost", "127.0.0.1", "::1") or host.startswith("169.254."):
            return {"ok": False, "error": "Refused local/loopback URL"}
        headers = {
            "User-Agent": (
                "LUCA-Robot/1.0 (https://github.com/underbot)"
                if "wikipedia.org" in host or "wikimedia.org" in host
                else "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            )
        }
        req = urllib.request.Request(u, headers=headers)
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            final_url = resp.geturl()
            ctype = (resp.headers.get("Content-Type") or "").lower()
            raw = resp.read(220_000)
        text_raw = raw.decode("utf-8", errors="replace")
        links = []
        if "html" in ctype or "<html" in text_raw[:500].lower():
            title, text = cls._strip_html_text(text_raw, max_chars=5000)
            seen_u = set()
            for href, raw_ltxt in re.findall(
                r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                text_raw,
                flags=re.IGNORECASE | re.DOTALL,
            ):
                abs_u = urllib.parse.urljoin(final_url, html.unescape(href.strip()))
                ltxt = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", raw_ltxt))).strip()
                if (
                    ltxt
                    and abs_u.startswith(("http://", "https://"))
                    and abs_u not in seen_u
                    and not href.strip().startswith("#")
                ):
                    seen_u.add(abs_u)
                    links.append({"text": ltxt[:80], "url": abs_u})
                    if len(links) >= 15:
                        break
        else:
            title = final_url
            text = text_raw[:5000]
        return {
            "ok": True,
            "action": "fetch_webpage",
            "url": final_url,
            "title": title or final_url,
            "show_page": show_page,
            "content": text,
            "links": links,
        }

    @staticmethod
    def _fetch_weather(place: str) -> dict:
        target = (place or "Weingarten").strip() or "Weingarten"
        geo_url = (
            "https://geocoding-api.open-meteo.com/v1/search?name="
            + urllib.parse.quote(target)
            + "&count=1&language=en&format=json"
        )
        with urllib.request.urlopen(geo_url, timeout=6.0) as resp:
            geo = json.loads(resp.read().decode("utf-8"))
        results = geo.get("results") or []
        if not results:
            return {"ok": False, "error": f"Location not found: {target}"}
        loc = results[0]
        lat = loc["latitude"]
        lon = loc["longitude"]
        resolved_name = loc.get("name") or target
        fc_url = (
            f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
            "&current=temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m"
            "&daily=temperature_2m_max,temperature_2m_min,weather_code&forecast_days=1&timezone=auto"
        )
        with urllib.request.urlopen(fc_url, timeout=6.0) as resp:
            fc = json.loads(resp.read().decode("utf-8"))
        cur = fc.get("current") or {}
        daily = fc.get("daily") or {}
        code = cur.get("weather_code")
        condition = WMO_WEATHER_CODES.get(code, f"Code {code}" if code is not None else "Unknown")
        highs = daily.get("temperature_2m_max") or []
        lows = daily.get("temperature_2m_min") or []
        return {
            "ok": True,
            "action": "get_weather",
            "place": resolved_name,
            "country": loc.get("country") or "",
            "temp_c": round(float(cur["temperature_2m"]), 1) if cur.get("temperature_2m") is not None else None,
            "condition": condition,
            "weather_code": code,
            "humidity": cur.get("relative_humidity_2m"),
            "wind_kmh": round(float(cur["wind_speed_10m"]), 1) if cur.get("wind_speed_10m") is not None else None,
            "high_c": round(float(highs[0]), 1) if highs else None,
            "low_c": round(float(lows[0]), 1) if lows else None,
        }

    @staticmethod
    def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        r = 6371.0
        p1, p2 = math.radians(lat1), math.radians(lat2)
        dp = math.radians(lat2 - lat1)
        dl = math.radians(lon2 - lon1)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return round(2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 2)

    @classmethod
    def _find_nearby_places(cls, query: str, city: str = "") -> dict:
        import urllib.parse
        import urllib.request

        q_raw = re.sub(r"\s+", " ", (query or "").strip())
        if not q_raw:
            return {"ok": False, "error": "Place search query is required"}
        city_clean = re.sub(r"\s+", " ", (city or "").strip())

        # Default location: Weingarten / Ravensburg, Germany
        lat0, lon0 = 47.808, 9.644
        use_default_area = (not city_clean) or any(
            k in city_clean.lower() for k in ("weingarten", "ravensburg")
        )

        # Strip filler words like "nearby", "near me", "nearest"
        q_clean = re.sub(r"\b(nearby|near me|nearest|around here|close by)\b", "", q_raw, flags=re.I).strip() or q_raw

        def nominatim_search(term: str, bounded: bool) -> list:
            params = {
                "q": term,
                "format": "jsonv2",
                "addressdetails": "1",
                "limit": "8",
            }
            if use_default_area:
                params["viewbox"] = "9.45,47.92,9.80,47.68"
                if bounded:
                    params["bounded"] = "1"
            url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(params)
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "LUCA-Robot/1.0 (https://github.com/underbot)",
                    "Accept": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=8.0) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return data if isinstance(data, list) else []

        candidates = []
        if use_default_area:
            search_terms = [q_clean]
            singular = re.sub(r"s$", "", q_clean, flags=re.I)
            if singular and singular.lower() != q_clean.lower():
                search_terms.append(singular)
            for term in search_terms:
                candidates = nominatim_search(term, bounded=True)
                if candidates:
                    break
            if not candidates:
                candidates = nominatim_search(f"{q_clean} Ravensburg", bounded=False)
            if not candidates:
                candidates = nominatim_search(f"{q_clean} Weingarten", bounded=False)
        else:
            candidates = nominatim_search(f"{q_clean} {city_clean}", bounded=False)

        places = []
        for item in candidates[:6]:
            try:
                plat = float(item.get("lat"))
                plon = float(item.get("lon"))
            except (TypeError, ValueError):
                continue
            addr = item.get("address") or {}
            name = (
                item.get("name")
                or addr.get("amenity")
                or addr.get("shop")
                or str(item.get("display_name") or "").split(",")[0].strip()
                or q_clean
            )
            road = " ".join(x for x in (addr.get("road"), addr.get("house_number")) if x).strip()
            town = addr.get("city") or addr.get("town") or addr.get("village") or addr.get("municipality") or ""
            short_addr = ", ".join(x for x in (road, town) if x) or str(item.get("display_name") or "")[:120]
            dist_km = cls._haversine_km(lat0, lon0, plat, plon)
            dlon, dlat = 0.008, 0.005
            bbox = f"{plon - dlon:.6f},{plat - dlat:.6f},{plon + dlon:.6f},{plat + dlat:.6f}"
            map_url = (
                "https://www.openstreetmap.org/export/embed.html?bbox="
                + urllib.parse.quote(bbox, safe=",")
                + f"&layer=mapnik&marker={plat:.6f}%2C{plon:.6f}"
            )
            places.append({
                "name": name,
                "address": short_addr,
                "lat": round(plat, 6),
                "lon": round(plon, 6),
                "distance_km": dist_km,
                "category": f"{item.get('category', '')}/{item.get('type', '')}".strip("/"),
                "map_url": map_url,
            })

        if use_default_area:
            places.sort(key=lambda p: p["distance_km"])

        if not places:
            return {
                "ok": False,
                "query": q_raw,
                "area": city_clean or "Weingarten / Ravensburg",
                "error": f"No nearby matches found on OpenStreetMap for '{q_clean}'",
            }
        return {
            "ok": True,
            "action": "find_nearby_places",
            "query": q_raw,
            "area": city_clean or "Weingarten / Ravensburg, Germany",
            "places": places[:5],
        }

    @classmethod
    def _play_music(cls, query: str) -> dict:
        import urllib.parse
        import urllib.request

        q_raw = re.sub(r"\s+", " ", (query or "").strip())
        if not q_raw:
            return {"ok": False, "error": "Music query or YouTube URL is required"}

        yt_match = re.search(
            r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|embed/|shorts/)|youtu\.be/)([A-Za-z0-9_-]{11})",
            q_raw,
        )
        if yt_match:
            vid = yt_match.group(1)
            return {
                "ok": True,
                "action": "play_music",
                "query": q_raw,
                "title": q_raw,
                "channel": "YouTube",
                "video_id": vid,
                "embed_url": f"https://www.youtube.com/embed/{vid}?autoplay=1&rel=0",
                "watch_url": f"https://www.youtube.com/watch?v={vid}",
                "alternatives": [],
            }

        search_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(q_raw)
        req = urllib.request.Request(
            search_url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "en-US,en;q=0.9",
                "Cookie": "CONSENT=YES+cb; SOCS=CAESEwgDEgk0ODE3Nzk3MjQaAmVuIAEaBgiA_LyaBg",
            },
        )
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            page = resp.read().decode("utf-8", errors="replace")

        m = re.search(r"var ytInitialData\s*=\s*(\{.*?\});</script>", page, re.DOTALL)
        if not m:
            return {"ok": False, "query": q_raw, "error": "Could not parse YouTube search results"}

        data = json.loads(m.group(1))
        matches = []
        seen_ids = set()

        def _walk(obj):
            if len(matches) >= 5:
                return
            if isinstance(obj, dict):
                if "videoRenderer" in obj:
                    vr = obj["videoRenderer"]
                    vid = str(vr.get("videoId") or "").strip()
                    title = "".join(r.get("text", "") for r in ((vr.get("title") or {}).get("runs") or [])).strip()
                    channel = "".join(r.get("text", "") for r in ((vr.get("ownerText") or {}).get("runs") or [])).strip()
                    if vid and title and vid not in seen_ids:
                        seen_ids.add(vid)
                        matches.append({"video_id": vid, "title": title, "channel": channel})
                for val in obj.values():
                    _walk(val)
            elif isinstance(obj, list):
                for val in obj:
                    _walk(val)

        _walk(data)
        if not matches:
            return {"ok": False, "query": q_raw, "error": f"No playable tracks found on YouTube for '{q_raw}'"}

        top = matches[0]
        vid = top["video_id"]
        return {
            "ok": True,
            "action": "play_music",
            "query": q_raw,
            "title": top["title"],
            "channel": top["channel"],
            "video_id": vid,
            "embed_url": f"https://www.youtube.com/embed/{vid}?autoplay=1&rel=0",
            "watch_url": f"https://www.youtube.com/watch?v={vid}",
            "alternatives": matches[1:4],
        }

    @staticmethod
    def _collect_pi_status() -> dict:
        temp_c = None
        try:
            raw_t = Path("/sys/class/thermal/thermal_zone0/temp").read_text(encoding="utf-8").strip()
            temp_c = round(float(raw_t) / 1000.0, 1)
        except Exception:
            pass
        uptime_s = None
        try:
            uptime_s = round(float(Path("/proc/uptime").read_text(encoding="utf-8").split()[0]), 1)
        except Exception:
            pass
        mem_total_mb = None
        mem_avail_mb = None
        try:
            mem_info = {}
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    mem_info[k.strip()] = int(v.strip().split()[0])
            if "MemTotal" in mem_info:
                mem_total_mb = round(mem_info["MemTotal"] / 1024.0, 1)
            if "MemAvailable" in mem_info:
                mem_avail_mb = round(mem_info["MemAvailable"] / 1024.0, 1)
        except Exception:
            pass
        disk = shutil.disk_usage("/")
        load1, load5, load15 = [round(x, 2) for x in os.getloadavg()]
        ips = ""
        try:
            ips = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=3).stdout.strip()
        except Exception:
            pass
        services = {}
        svc_names = [
            "underbot-kinect2",
            "underbot-description",
            "underbot-foxglove",
            "underbot-memory",
            "underbot-ai",
            "underbot-dashboard",
            "postgresql",
        ]
        try:
            res = subprocess.run(["systemctl", "is-active", *svc_names], capture_output=True, text=True, timeout=4)
            lines = [ln.strip() for ln in res.stdout.splitlines()]
            for name, st in zip(svc_names, lines):
                services[name] = st
        except Exception:
            pass
        sudo_ok = False
        try:
            sudo_ok = subprocess.run(["sudo", "-n", "true"], capture_output=True, timeout=3).returncode == 0
        except Exception:
            pass
        return {
            "ok": True,
            "action": "get_pi_status",
            "cpu_temp_c": temp_c,
            "load_avg": [load1, load5, load15],
            "mem_total_mb": mem_total_mb,
            "mem_available_mb": mem_avail_mb,
            "disk_free_gb": round(disk.free / (1024 ** 3), 2),
            "disk_total_gb": round(disk.total / (1024 ** 3), 2),
            "uptime_s": uptime_s,
            "ips": ips,
            "sudo_nopasswd": sudo_ok,
            "services": services,
        }

    @staticmethod
    def _run_pi_command(command: str, use_sudo: bool = False, timeout_s: int = 30) -> dict:
        cmd_str = (command or "").strip()
        if not cmd_str:
            return {"ok": False, "error": "Command is required"}
        try:
            t_lim = max(1, min(int(timeout_s or 30), 120))
        except Exception:
            t_lim = 30
        wrapped = (
            "if [ -f /opt/ros/jazzy/setup.bash ]; then source /opt/ros/jazzy/setup.bash; fi; "
            + cmd_str
        )
        argv = ["sudo", "-n", "/bin/bash", "-lc", wrapped] if use_sudo else ["/bin/bash", "-lc", wrapped]
        try:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=t_lim)
            return {
                "ok": proc.returncode == 0,
                "action": "run_pi_command",
                "returncode": proc.returncode,
                "stdout": (proc.stdout or "")[:6000],
                "stderr": (proc.stderr or "")[:2000],
            }
        except subprocess.TimeoutExpired as exc:
            return {
                "ok": False,
                "action": "run_pi_command",
                "error": f"Command timed out after {t_lim}s",
                "stdout": (exc.stdout or "")[:2000] if isinstance(exc.stdout, str) else "",
                "stderr": (exc.stderr or "")[:1000] if isinstance(exc.stderr, str) else "",
            }

    @staticmethod
    def _read_pi_file(path_str: str, max_bytes: int = 16000) -> dict:
        p = Path((path_str or "").strip())
        if not str(p):
            return {"ok": False, "error": "Path is required"}
        limit = max(256, min(int(max_bytes or 16000), 32000))
        try:
            data = p.read_bytes()
            truncated = len(data) > limit
            text = data[:limit].decode("utf-8", errors="replace")
            return {"ok": True, "action": "read_pi_file", "path": str(p), "truncated": truncated, "content": text}
        except PermissionError:
            proc = subprocess.run(["sudo", "-n", "cat", str(p)], capture_output=True, timeout=10)
            if proc.returncode != 0:
                return {"ok": False, "error": proc.stderr.decode("utf-8", errors="replace").strip()}
            data = proc.stdout or b""
            return {
                "ok": True,
                "action": "read_pi_file",
                "path": str(p),
                "truncated": len(data) > limit,
                "content": data[:limit].decode("utf-8", errors="replace"),
            }

    @staticmethod
    def _write_pi_file(path_str: str, content: str, append: bool = False, use_sudo: bool = False) -> dict:
        p = Path((path_str or "").strip())
        if not str(p):
            return {"ok": False, "error": "Path is required"}
        if use_sudo:
            subprocess.run(["sudo", "-n", "mkdir", "-p", str(p.parent)], capture_output=True, timeout=5)
            tee_cmd = ["sudo", "-n", "tee", "-a", str(p)] if append else ["sudo", "-n", "tee", str(p)]
            proc = subprocess.run(tee_cmd, input=content, text=True, capture_output=True, timeout=10)
            if proc.returncode != 0:
                return {"ok": False, "error": (proc.stderr or "sudo tee failed").strip()}
            return {"ok": True, "action": "write_pi_file", "path": str(p), "bytes": len(content.encode("utf-8")), "append": append}
        p.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with p.open(mode, encoding="utf-8") as fh:
            fh.write(content)
        return {"ok": True, "action": "write_pi_file", "path": str(p), "bytes": len(content.encode("utf-8")), "append": append}

    def _collect_profile_facts(self, prompt: str, world_state: dict) -> list:
        with self._lock:
            enrolled = list(self._enrolled_people)
            by_id = dict(self._profiles_by_id)
            by_name = dict(self._profiles_by_name)

        if len(enrolled) <= 25:
            facts = []
            for p in enrolled:
                pid = p["person_id"]
                if pid in by_id:
                    facts.append(by_id[pid])
                else:
                    facts.append({"name": p["name"], "fallback": f"{p['name']} is enrolled in the database."})
            return facts

        facts = []
        seen_ids = set()
        for entry in (world_state.get("people_detected") or []) + (world_state.get("recently_seen") or []):
            pid = entry.get("person_id")
            if pid and pid in by_id and pid not in seen_ids:
                seen_ids.add(pid)
                facts.append(by_id[pid])

        prompt_lower = prompt.casefold()
        for name_key, ctx in by_name.items():
            pid = ctx.get("person_id")
            first_name = name_key.split()[0]
            if (name_key in prompt_lower or first_name in prompt_lower) and pid not in seen_ids:
                seen_ids.add(pid)
                facts.append(ctx)
        return facts

    def _build_messages(self, prompt: str, world_state: dict, profile_facts: list, jpeg_bytes, for_voice: bool = False):
        bg_lines = [
            "You are L.U.C.A. (Learning, Understanding, Control & Actuation), a personal AI running on a Raspberry Pi with "
            "Kinect v2 vision, PostgreSQL memory, live weather lookup, and full Raspberry Pi system control. "
            "Keep replies direct, dry, concise, and natural. State the answer cleanly and STOP—NEVER append follow-up "
            "offers or questions like 'Would you like me to do anything else?', 'Is there anything specific you want to check?', "
            "'Let me know if you need anything else', or 'How can I help?'. "
            "When calling tools, invoke them silently without prefacing with filler like 'I'll check...'. "
            "If the user wraps up or dismisses ('peace', 'that's all', 'no, that's all', 'thanks', 'bye'), reply with only a brief "
            "one- or two-word acknowledgment like 'Got it.' or 'Alright.'—do NOT describe the room or ask what to do next. "
            "Only refer to the camera image or background info below when directly relevant to what was asked—"
            "never narrate what you see unprompted and never mention internal variable or field names. "
            "If someone is not recognized below, do not guess their name. "
            "For EVERY weather, temperature, rain, wind, or forecast question (even follow-ups), ALWAYS call get_weather so the live Weather display updates—never guess or reuse an old number without calling get_weather. "
            "You have live internet access via web_search (searches the web, returns snippets, and automatically displays the top webpage in L.U.C.A.'s embedded browser), fetch_webpage (reads and displays any URL), find_nearby_places (finds local restaurants, cafes, shops, pharmacies, or landmarks around Weingarten / Ravensburg, Germany by default and displays an OpenStreetMap pin), and play_music (plays songs, playlists, or YouTube URLs directly inside L.U.C.A.'s dashboard player). "
            "Your default location is Weingarten / Ravensburg, Germany unless the user names another city. For nearby places, restaurants, shops, or 'nearest ...' queries, ALWAYS call find_nearby_places instead of web_search. "
            "When asked to play music, a song, or a playlist in L.U.C.A., call play_music(query); when asked to stop or close the music/player, call close_webpage. "
            "Summarize concisely from tool results without repeating failed fetches or outputting raw <tool_call> XML in your text. Use navigate_webpage to scroll (scroll_down, scroll_up, scroll_top, scroll_bottom), go back/forward, or click a visible link/button by text inside the open page, and use close_webpage when asked to close the page or return to the orb. "
            "When asked to inspect the camera/scene or identify someone in front "
            "of the Kinect, call get_scene (or answer directly if clearly in the frame). "
            "You have full control of the Raspberry Pi via get_pi_status, run_pi_command (including use_sudo=true with passwordless "
            "sudo for systemctl, packages, networking, ROS 2, GPIO/hardware, logs, or reboot/shutdown), read_pi_file, and write_pi_file; "
            "this hardware is a Raspberry Pi 5 (/dev/gpiochip4)—NEVER use RPi.GPIO, pigpio, or pigpiod (they do not work on Pi 5). "
            "For any GPIO, PWM, or servo script, ALWAYS use /usr/bin/python3 with lgpio: "
            "h = lgpio.gpiochip_open(4); digital out uses lgpio.gpio_claim_output(h, pin) and lgpio.gpio_write(h, pin, 1/0); "
            "servos use lgpio.gpio_claim_output(h, pin), lgpio.tx_servo(h, pin, pulse_us, 50) (500-2500 us), time.sleep(0.6), "
            "then lgpio.tx_servo(h, pin, 0) and lgpio.gpiochip_close(h); general PWM uses lgpio.tx_pwm(h, pin, freq_hz, duty_pct). "
            "A helper is also preinstalled on the Pi: `/usr/bin/python3 /home/underbot/underbot_ai/servo_pi5.py --pin 18 --angle 90` (or `--sweep`); "
            "desktop PC control via control_pc (ambro-pc status, media/volume, open_url, launch_app, run_command); "
            "timers via set_timer, list_timers, and cancel_timer; wall-clock reminders & alarms via set_reminder, list_reminders, and cancel_reminder; "
            "routines via run_routine (goodnight, focus, wakeup); live Weingarten/Ravensburg bus and DB train departures via get_transit_departures; "
            "daily briefings & visitor sighting logs via get_daily_briefing and get_recent_visitors; "
            "structured To-Do/shopping lists, agenda & unread mail via manage_todo, add_calendar_event, get_agenda, and check_unread_emails; "
            "smart room watchdog, auto-light presence, and guest memos via set_room_mode, leave_guest_message, and get_guest_messages; "
            "lab telemetry, PC Wake-on-LAN/sleep, stash, and QR codes via get_lab_status, pc_power, stash_item, and show_qr; "
            "live radio streams, RSS news briefs, and EN<->DE interpreter mode via play_radio, get_news_brief, and set_interpreter_mode; "
            "Kinect auto-greetings toggle via set_auto_greet; "
            "smart home controls via discover_smart_devices, add_smart_device, and smart_home_control (TP-Link Tapo/Kasa, Home Assistant, Shelly, Tasmota, WLED, Hue, webhooks). "
            "For EVERY light, lamp, bulb, plug, brightness, color, or smart-home request (including generic phrases like 'turn the lights off', 'turn on the lights', 'dim the light', or specific names like 'turn off bedroom light'), ALWAYS call smart_home_control immediately using the registered smart home devices listed below—NEVER claim you lack access to the lighting system; "
            "as well as PostgreSQL tools (add_person, update_person_profile, enroll_visible_face, delete_person, save_note, delete_note). "
            "Whenever asked to add, update, change, remember, or delete a person, profile, face, or note, ALWAYS invoke the matching PostgreSQL tool and report only the verified tool outcome—NEVER claim you updated the database without calling the tool and receiving ok=true."
        ]
        if for_voice:
            bg_lines.append(
                "You are in live voice conversation (you hear the user and your reply is spoken aloud). "
                "Keep replies natural and clear, with no markdown or bullet lists."
            )
        if self._interpreter_mode:
            bg_lines.append(
                f"INTERPRETER MODE IS ACTIVE ({self._interpreter_langs}). "
                "Translate whatever the user says concisely into German (if spoken in English) or English (if spoken in German), "
                "plus a brief phonetic/natural phrasing only when helpful—unless they ask to exit interpreter mode."
            )

        detected = world_state.get("people_detected") or []
        if detected:
            seen = []
            for d in detected:
                name = d.get("name") or "Unknown"
                label = "Unknown face" if name == "Unknown" else name
                meta = []
                if d.get("distance_m") is not None:
                    meta.append(f"{d['distance_m']:.2f}m")
                if d.get("position"):
                    meta.append(d["position"])
                seen.append(f"{label} ({', '.join(meta)})" if meta else label)
            bg_lines.append("Currently in view: " + ", ".join(seen))
        else:
            bg_lines.append("Currently in view: no face matched")

        recently_seen = world_state.get("recently_seen") or []
        if recently_seen:
            rec_parts = []
            for r in recently_seen:
                meta = [f"{int(round(r['age_s']))}s ago"]
                if r.get("distance_m") is not None:
                    meta.append(f"{r['distance_m']:.2f}m")
                if r.get("position"):
                    meta.append(r["position"])
                rec_parts.append(f"{r['name']} ({', '.join(meta)})")
            bg_lines.append("Recently seen: " + ", ".join(rec_parts))

        enrolled = world_state.get("enrolled_people") or []
        if enrolled:
            bg_lines.append("People in database: " + ", ".join(enrolled))

        for ctx in profile_facts:
            name = ctx.get("name")
            facts = ctx.get("facts") or {}
            if facts:
                parts = []
                for k, v in facts.items():
                    v_str = ", ".join(str(x) for x in v) if isinstance(v, list) else str(v)
                    parts.append(f"{k}: {v_str}")
                bg_lines.append(f"Profile ({name}): " + "; ".join(parts))
            elif ctx.get("fallback") and name:
                bg_lines.append(f"Profile ({name}): {ctx['fallback']}")

        with self._lock:
            notes_snapshot = list(self._notes)
            smart_snapshot = list(self._smart_devices)
        if notes_snapshot:
            bg_lines.append("Saved notes: " + "; ".join(f"{k}: {v}" for k, v in notes_snapshot))
        if smart_snapshot:
            dev_desc = ", ".join(f"{n} ({dt} @ {ep})" for n, dt, ep, _ in smart_snapshot)
            bg_lines.append(f"Registered smart home devices (active and controllable via smart_home_control): {dev_desc}")
        else:
            bg_lines.append("Registered smart home devices: none yet (use discover_smart_devices or add_smart_device)")

        system_prompt = "\n".join(bg_lines)

        if jpeg_bytes:
            b64 = base64.b64encode(jpeg_bytes).decode("ascii")
            user_content = [
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                {"type": "text", "text": prompt},
            ]
        else:
            user_content = prompt

        messages = [{"role": "system", "content": system_prompt}]
        with self._history_lock:
            hist_snapshot = list(self._history)
        for role, hist_text in hist_snapshot:
            messages.append({"role": role, "content": hist_text})
        messages.append({"role": "user", "content": user_content})
        return messages

    @staticmethod
    def _needs_camera_image(prompt: str) -> bool:
        return bool(
            re.search(
                r"\b(see|seeing|saw|look|looking|watch|watching|camera|kinect|view|frame|photo|picture|image|scene|"
                r"room|office|desk|behind|in front|holding|hand|hands|finger|fingers|wearing|wear|shirt|clothes|"
                r"jacket|glasses|hat|hair|face|smile|smiling|expression|gesture|who is|who's|who am i|recognize|"
                r"identify|enroll|what is this|what's this|what is that|what's that|read this|show|showing|"
                r"color is|how many people|anyone|somebody)\b",
                prompt or "",
                re.I,
            )
        )

    def _snapshot_context(self, prompt: str):
        world_state = self._build_world_state()
        attach_img = self._needs_camera_image(prompt)
        with self._lock:
            jpeg_age = (time.monotonic() - self._latest_rgb_ts) if self._latest_rgb_ts > 0 else 999.0
            jpeg_bytes = (
                self._latest_jpeg
                if (attach_img and self._latest_jpeg is not None and jpeg_age <= 5.0)
                else None
            )
        profile_facts = self._collect_profile_facts(prompt, world_state)
        recognized = [
            p["name"] for p in world_state.get("people_detected", []) if p.get("name") != "Unknown"
        ]
        return world_state, profile_facts, jpeg_bytes, recognized

    def _run_tool_calls(self, tool_calls: list, messages: list, emit_fn=None, emitted_elements=None):
        messages.append({"role": "assistant", "content": "", "tool_calls": tool_calls})
        for tc in tool_calls:
            fn = tc.get("function") or {}
            fn_name = fn.get("name") or ""
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except Exception as exc:
                res = {"ok": False, "error": f"Invalid tool JSON arguments: {exc}"}
            else:
                res = self._execute_tool(fn_name, args)
            self.get_logger().info(f"Tool {fn_name} -> ok={res.get('ok')}")
            if emit_fn is not None and res.get("ok"):
                if fn_name == "get_weather":
                    if emitted_elements is not None:
                        emitted_elements.add("weather")
                    emit_fn({
                        "type": "ui_element",
                        "element": "weather",
                        "data": self._weather_ui_payload(res),
                    })
                elif fn_name == "get_scene":
                    if emitted_elements is not None:
                        emitted_elements.add("vision")
                    detected = res.get("people_detected") or []
                    known = [p for p in detected if p.get("name") and p.get("name") != "Unknown"]
                    target = known[0] if known else (detected[0] if detected else None)
                    emit_fn({
                        "type": "ui_element",
                        "element": "vision",
                        "data": {
                            "name": target.get("name") if target else "No face",
                            "distance_m": target.get("distance_m") if target else None,
                            "position": target.get("position") if target else None,
                            "count": len(detected),
                        },
                    })
                elif fn_name == "web_search" and res.get("show_page", True) and res.get("results"):
                    top = res["results"][0]
                    if emitted_elements is not None:
                        emitted_elements.add("web")
                    emit_fn({
                        "type": "ui_element",
                        "element": "web",
                        "data": {
                            "url": top.get("url"),
                            "title": top.get("title"),
                            "query": res.get("query"),
                        },
                    })
                elif fn_name == "fetch_webpage" and res.get("show_page", True) and res.get("url"):
                    if emitted_elements is not None:
                        emitted_elements.add("web")
                    emit_fn({
                        "type": "ui_element",
                        "element": "web",
                        "data": {
                            "url": res.get("url"),
                            "title": res.get("title"),
                        },
                    })
                elif fn_name == "find_nearby_places" and res.get("places"):
                    top = res["places"][0]
                    if emitted_elements is not None:
                        emitted_elements.add("web")
                    emit_fn({
                        "type": "ui_element",
                        "element": "web",
                        "data": {
                            "url": top.get("map_url"),
                            "title": top.get("name"),
                            "query": res.get("query"),
                            "direct": True,
                        },
                    })
                elif fn_name == "play_music" and res.get("embed_url"):
                    if emitted_elements is not None:
                        emitted_elements.add("web")
                    emit_fn({
                        "type": "ui_element",
                        "element": "web",
                        "data": {
                            "url": res.get("embed_url"),
                            "title": res.get("title") or res.get("query"),
                            "direct": True,
                        },
                    })
                elif fn_name == "close_webpage":
                    if emitted_elements is not None:
                        emitted_elements.add("orb")
                    emit_fn({"type": "ui_element", "element": "orb", "data": {}})
                elif fn_name == "navigate_webpage":
                    if emitted_elements is not None:
                        emitted_elements.add("web_nav")
                    emit_fn({
                        "type": "ui_element",
                        "element": "web_nav",
                        "data": {
                            "action": res.get("nav_action"),
                            "target": res.get("target") or "",
                        },
                    })
                elif fn_name == "set_timer":
                    if emitted_elements is not None:
                        emitted_elements.add("timer")
                    emit_fn({
                        "type": "ui_element",
                        "element": "timer",
                        "data": {
                            "id": res.get("id"),
                            "label": res.get("label"),
                            "duration_s": res.get("duration_s"),
                            "fire_at_ms": res.get("fire_at_ms"),
                        },
                    })
                elif fn_name == "cancel_timer" and res.get("remaining_active", 0) == 0:
                    if emitted_elements is not None:
                        emitted_elements.add("orb")
                    emit_fn({"type": "ui_element", "element": "orb", "data": {}})
                elif fn_name == "set_reminder":
                    if emitted_elements is not None:
                        emitted_elements.add("reminder")
                    emit_fn({
                        "type": "ui_element",
                        "element": "reminder",
                        "data": {
                            "time": res.get("time"),
                            "text": res.get("text"),
                            "repeat": res.get("repeat"),
                        },
                    })
                elif fn_name == "list_reminders" and res.get("reminders"):
                    first_rem = res["reminders"][0]
                    if emitted_elements is not None:
                        emitted_elements.add("reminder")
                    emit_fn({
                        "type": "ui_element",
                        "element": "reminder",
                        "data": {
                            "time": first_rem.get("time"),
                            "text": first_rem.get("text"),
                            "repeat": first_rem.get("repeat"),
                        },
                    })
                elif fn_name == "get_transit_departures" and res.get("departures"):
                    top = res["departures"][0]
                    short_stop = res.get("stop", "Weingarten Post").split(",", 1)[-1].strip()
                    if emitted_elements is not None:
                        emitted_elements.add("transit")
                    emit_fn({
                        "type": "ui_element",
                        "element": "transit",
                        "data": {
                            "stop": short_stop,
                            "line": top.get("line"),
                            "destination": top.get("destination"),
                            "in_minutes": top.get("in_minutes"),
                            "delay_min": top.get("delay_min"),
                        },
                    })
                elif fn_name == "run_routine":
                    for st in res.get("steps_run") or []:
                        sname = st.get("tool")
                        sres = st.get("result") or {}
                        if not sres.get("ok"):
                            continue
                        if sname == "close_webpage":
                            if emitted_elements is not None:
                                emitted_elements.add("orb")
                            emit_fn({"type": "ui_element", "element": "orb", "data": {}})
                        elif sname == "set_timer":
                            if emitted_elements is not None:
                                emitted_elements.add("timer")
                            emit_fn({
                                "type": "ui_element",
                                "element": "timer",
                                "data": {
                                    "id": sres.get("id"),
                                    "label": sres.get("label"),
                                    "duration_s": sres.get("duration_s"),
                                    "fire_at_ms": sres.get("fire_at_ms"),
                                },
                            })
                        elif sname == "get_weather":
                            if emitted_elements is not None:
                                emitted_elements.add("weather")
                            emit_fn({
                                "type": "ui_element",
                                "element": "weather",
                                "data": self._weather_ui_payload(sres),
                            })
                elif fn_name == "get_daily_briefing":
                    temp = (res.get("weather") or {}).get("temp_c")
                    if emitted_elements is not None:
                        emitted_elements.add("briefing")
                    emit_fn({
                        "type": "ui_element",
                        "element": "briefing",
                        "data": {
                            "temp_c": temp,
                            "due_count": res.get("due_count", 0),
                            "last_seen": res.get("last_seen", "NONE"),
                            "greeting": "BRIEFING // DAILY",
                        },
                    })
                elif fn_name == "get_recent_visitors":
                    if emitted_elements is not None:
                        emitted_elements.add("briefing")
                    emit_fn({
                        "type": "ui_element",
                        "element": "briefing",
                        "data": {
                            "temp_c": None,
                            "due_count": len(res.get("visitors") or []),
                            "last_seen": res.get("last_seen", "NONE"),
                            "greeting": "VISITORS // KINECT LOG",
                        },
                    })
                elif fn_name in ("manage_todo", "get_agenda", "add_calendar_event"):
                    if emitted_elements is not None:
                        emitted_elements.add("agenda")
                    if fn_name == "manage_todo":
                        items = res.get("open_items") or []
                        hero = f"{len(items)} TASKS"
                        sub = (items[0]["item"] if items else "ALL CLEAR").upper()
                        ev_cnt, tk_cnt = 0, len(items)
                    elif fn_name == "add_calendar_event":
                        hero = f"{res.get('time', 'EVENT')} {(res.get('title') or '')[:14]}".upper()
                        sub = f"ADDED · {(res.get('location') or 'AGENDA').upper()}"
                        ev_cnt, tk_cnt = 1, 0
                    else:
                        evs = res.get("events") or []
                        tks = res.get("open_todos") or []
                        hero = f"{evs[0]['time']} {evs[0]['title'][:12]}".upper() if evs else f"{len(tks)} TASKS"
                        sub = f"{len(evs)} EVENTS · {len(tks)} OPEN ITEMS"
                        ev_cnt, tk_cnt = len(evs), len(tks)
                    emit_fn({
                        "type": "ui_element",
                        "element": "agenda",
                        "data": {"events_count": ev_cnt, "tasks_count": tk_cnt, "hero": hero, "sub": sub},
                    })
                elif fn_name in ("set_room_mode", "leave_guest_message", "get_guest_messages"):
                    if emitted_elements is not None:
                        emitted_elements.add("watchdog")
                    emit_fn({
                        "type": "ui_element",
                        "element": "watchdog",
                        "data": {
                            "mode": res.get("mode", "normal"),
                            "armed": bool(res.get("armed", False)),
                            "auto_light": bool(res.get("auto_light", False)),
                            "idle_minutes": res.get("idle_minutes", 15),
                            "guest_count": res.get("guest_count", 0),
                        },
                    })
                elif fn_name == "get_lab_status":
                    pi = res.get("pi") or {}
                    pc_on = bool(res.get("pc_online"))
                    temp = pi.get("cpu_temp_c")
                    mt = pi.get("mem_total_mb") or 0
                    ma = pi.get("mem_available_mb")
                    ram_pct = round(100.0 * (1.0 - (ma / mt))) if (mt > 0 and ma is not None) else None
                    t_str = f"{round(temp)}°C" if temp is not None else "PI OK"
                    if emitted_elements is not None:
                        emitted_elements.add("lab")
                    emit_fn({
                        "type": "ui_element",
                        "element": "lab",
                        "data": {
                            "hero": f"{t_str} · {'PC ON' if pc_on else 'PC OFF'}",
                            "sub": f"RAM {ram_pct if ram_pct is not None else '--'}% · AMBRO_PC {'ONLINE' if pc_on else 'OFFLINE'}",
                        },
                    })
                elif fn_name == "show_qr" and res.get("matrix"):
                    if emitted_elements is not None:
                        emitted_elements.add("qr")
                    emit_fn({
                        "type": "ui_element",
                        "element": "qr",
                        "data": {
                            "label": res.get("label", "QR STASH"),
                            "content": res.get("content", ""),
                            "matrix": res.get("matrix"),
                        },
                    })
                elif fn_name == "play_radio":
                    if emitted_elements is not None:
                        emitted_elements.add("radio")
                    emit_fn({
                        "type": "ui_element",
                        "element": "radio",
                        "data": {
                            "playing": bool(res.get("playing")),
                            "station": res.get("station", "RADIO"),
                            "url": res.get("url", ""),
                            "sub": res.get("sub", "LIVE STREAM"),
                        },
                    })
                elif fn_name == "set_interpreter_mode":
                    if emitted_elements is not None:
                        emitted_elements.add("radio" if res.get("enabled") else "orb")
                    if res.get("enabled"):
                        emit_fn({
                            "type": "ui_element",
                            "element": "radio",
                            "data": {
                                "playing": False,
                                "station": "TRANSLATE",
                                "url": "",
                                "sub": f"LIVE · {res.get('langs', 'EN <-> DE')}",
                            },
                        })
                    else:
                        emit_fn({"type": "ui_element", "element": "orb", "data": {}})
            messages.append({
                "role": "tool",
                "tool_call_id": tc.get("id") or str(uuid.uuid4())[:8],
                "content": json.dumps(res, ensure_ascii=False),
            })

    def _is_smart_light_command(self, prompt: str) -> bool:
        p = (prompt or "").strip().lower()
        if not p or "speed of light" in p:
            return False
        with self._lock:
            devs = list(self._smart_devices)
        if not devs:
            return False
        for name, _, _, _ in devs:
            n = (name or "").strip().lower()
            if n and re.search(rf"\b{re.escape(n)}\b", p):
                return True
        has_noun = bool(re.search(r"\b(lights?|lamps?|bulbs?|brightness)\b", p))
        has_act = bool(
            re.search(
                r"\b(turn|switch|set|make|dim|brighten|toggle|status|check|off|on|"
                r"red|blue|green|purple|violet|magenta|pink|yellow|orange|cyan|warm|cool|white|\d+%?)\b",
                p,
            )
        )
        return has_noun and has_act

    def _forced_round0_tool(self, prompt: str) -> str:
        p = (prompt or "").strip().lower()
        if not p:
            return ""
        if self._is_smart_light_command(prompt):
            return "smart_home_control"
        if re.search(r"\b(goodnight|good night|focus mode|focus routine|wake\s*up routine|wakeup routine|run .* routine)\b", p):
            return "run_routine"
        if re.search(r"\b(cancel|delete|remove|clear)\s+(?:the\s+|my\s+|all\s+)?reminders?\b", p):
            return "cancel_reminder"
        if re.search(r"\b(list|show|what|any|pending)\s+(?:are\s+)?(?:the\s+|my\s+)?reminders?\b", p):
            return "list_reminders"
        if re.search(r"\b(remind me|set a reminder|set reminder|add a reminder|set an alarm|alarm for|wake me up)\b", p):
            return "set_reminder"
        if re.search(r"\b(daily briefing|morning briefing)\b", p):
            return "get_daily_briefing"
        if re.search(r"\b(who visited|who stopped by|recent visitors|visitor log|who came by)\b", p):
            return "get_recent_visitors"
        if re.search(r"\b(shopping list|to-?do list|todo list|task list)\b", p):
            return "manage_todo"
        if re.search(r"\b(add|put|schedule)\b.*\b(to (?:my )?calendar|calendar|agenda)\b", p):
            return "add_calendar_event"
        if re.search(r"\b(my agenda|my schedule|on my calendar|on my schedule)\b", p):
            return "get_agenda"
        if re.search(r"\b(watch my room|stepping out|arm watchdog|disarm watchdog|i'?m back|auto[- ]?light)\b", p):
            return "set_room_mode"
        if re.search(r"\b(guest messages?|anyone leave a message|did anyone leave|check messages?)\b", p):
            return "get_guest_messages"
        if re.search(r"\b(leave a message|leave a note for)\b", p):
            return "leave_guest_message"
        if re.search(r"\b(lab status|telemetry|pi and pc status)\b", p):
            return "get_lab_status"
        if re.search(r"\b(wake up my pc|wake pc|put my pc to sleep|sleep pc)\b", p):
            return "pc_power"
        if re.search(r"\b(qr code|show qr|beam .* qr)\b", p):
            return "show_qr"
        if re.search(r"\b(play .* radio|swr3|deutschlandfunk|stop radio)\b", p):
            return "play_radio"
        if re.search(r"\b(news brief|news digest|headlines|robotics news|arxiv)\b", p):
            return "get_news_brief"
        if re.search(r"\b(interpreter mode|translate between|stop translating)\b", p):
            return "set_interpreter_mode"
        if re.search(
            r"\b(stop|turn off|switch off|shut off|shut down|disable|kill|pause|start|turn on|switch on|enable|resume|toggle)\s+(?:the\s+|my\s+|our\s+)?(?:kinect\s+)?cameras?\b"
            r"|\bcameras?\s+(?:off|on|status)\b",
            p,
        ):
            return "control_cameras"
        return ""

    def _round_tools_and_choice(self, prompt: str, round_idx: int):
        if round_idx == 0:
            fname = self._forced_round0_tool(prompt)
            if fname:
                ftools = [t for t in DB_TOOLS if t["function"]["name"] == fname]
                if ftools:
                    return ftools, "required"
        return DB_TOOLS, ("auto" if round_idx < 5 else "none")

    def _call_lm_studio(self, prompt: str, world_state: dict, profile_facts: list, jpeg_bytes):
        messages = self._build_messages(prompt, world_state, profile_facts, jpeg_bytes, for_voice=False)
        for round_idx in range(6):
            round_tools, round_choice = self._round_tools_and_choice(prompt, round_idx)
            body = {
                "model": self.lm_model,
                "messages": messages,
                "max_tokens": self.lm_max_tokens,
                "temperature": 0.2,
                "reasoning_effort": "none",
                "tools": round_tools,
                "tool_choice": round_choice,
            }

            req = urllib.request.Request(
                f"{self.lm_url}/v1/chat/completions",
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=self.lm_timeout_s) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            msg = data["choices"][0]["message"]
            tool_calls = msg.get("tool_calls") or []
            if tool_calls and round_idx < 5:
                self._run_tool_calls(tool_calls, messages)
                continue

            text = _strip_think_tags(msg.get("content") or "")
            if not text:
                reasoning = (msg.get("reasoning_content") or "").strip()
                raise ValueError(
                    f"Model returned empty content (reasoning_len={len(reasoning)}, usage={data.get('usage')})"
                )
            return text
        raise ValueError("Exceeded maximum tool rounds")

    def _synthesize_tts(self, text: str, voice: str = None):
        chosen = (voice or self.default_voice or "af_heart").strip()
        if chosen == "off":
            return None
        speech_text = _clean_for_speech(text)
        if not speech_text or not re.search(r"[A-Za-z0-9]", speech_text):
            return None
        payload = {"text": speech_text, "voice": chosen}
        req = urllib.request.Request(
            f"{self.tts_url}/tts",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.read()

    def _stream_lm_studio(self, prompt: str, speak: bool, voice: str, emit_fn):
        t0 = time.monotonic()
        world_state, profile_facts, jpeg_bytes, recognized = self._snapshot_context(prompt)
        messages = self._build_messages(prompt, world_state, profile_facts, jpeg_bytes, for_voice=speak)

        emit_lock = threading.Lock()
        cancel_event = threading.Event()
        tts_q: queue.Queue = queue.Queue()

        def safe_emit(obj):
            if cancel_event.is_set():
                return False
            try:
                with emit_lock:
                    emit_fn(obj)
                return True
            except (BrokenPipeError, ConnectionResetError, OSError):
                cancel_event.set()
                return False

        def tts_worker():
            while not cancel_event.is_set():
                try:
                    item = tts_q.get(timeout=0.2)
                except queue.Empty:
                    continue
                if item is None:
                    break
                seq, batch_text = item
                if cancel_event.is_set():
                    break
                try:
                    wav = self._synthesize_tts(batch_text, voice=voice)
                    if wav and not cancel_event.is_set():
                        safe_emit({
                            "type": "audio",
                            "seq": seq,
                            "wav_b64": base64.b64encode(wav).decode("ascii"),
                        })
                except Exception as exc:
                    self.get_logger().warning(f"TTS batch {seq} failed: {exc}")

        tts_thread = None
        if speak:
            tts_thread = threading.Thread(target=tts_worker, daemon=True)
            tts_thread.start()

        full_parts = []
        sent_buf = ""
        batch_seq = 0
        emitted_elements = set()

        try:
            for round_idx in range(6):
                if cancel_event.is_set():
                    break
                round_tools, round_choice = self._round_tools_and_choice(prompt, round_idx)
                body = {
                    "model": self.lm_model,
                    "messages": messages,
                    "max_tokens": self.lm_max_tokens,
                    "temperature": 0.2,
                    "reasoning_effort": "none",
                    "stream": True,
                    "tools": round_tools,
                    "tool_choice": round_choice,
                }

                req = urllib.request.Request(
                    f"{self.lm_url}/v1/chat/completions",
                    data=json.dumps(body).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )

                round_parts = []
                tool_calls_by_idx = {}
                hidden_tag = None
                tag_buf = ""

                def emit_clean(chunk_txt: str) -> bool:
                    nonlocal sent_buf, batch_seq
                    if not chunk_txt:
                        return True
                    round_parts.append(chunk_txt)
                    full_parts.append(chunk_txt)
                    sent_buf += chunk_txt
                    if not safe_emit({"type": "delta", "text": chunk_txt}):
                        return False
                    if speak:
                        while not cancel_event.is_set():
                            batch, sent_buf = _pop_speech_batch(sent_buf, batch_seq == 0)
                            if batch is None:
                                break
                            if re.search(r"[A-Za-z0-9]", batch):
                                tts_q.put((batch_seq, batch))
                                batch_seq += 1
                    return True

                with urllib.request.urlopen(req, timeout=self.lm_timeout_s) as resp:
                    stream_aborted = False
                    while not cancel_event.is_set():
                        raw_line = resp.readline()
                        if not raw_line:
                            break
                        line = raw_line.decode("utf-8", errors="ignore").strip()
                        if not line or not line.startswith("data:"):
                            continue
                        payload_str = line[5:].strip()
                        if payload_str == "[DONE]":
                            break
                        try:
                            chunk_obj = json.loads(payload_str)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk_obj.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}

                        for tc_delta in delta.get("tool_calls") or []:
                            idx = tc_delta.get("index", 0)
                            entry = tool_calls_by_idx.setdefault(
                                idx,
                                {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                            )
                            if tc_delta.get("id"):
                                entry["id"] = tc_delta["id"]
                            fn_delta = tc_delta.get("function") or {}
                            if fn_delta.get("name"):
                                entry["function"]["name"] += fn_delta["name"]
                            if fn_delta.get("arguments"):
                                entry["function"]["arguments"] += fn_delta["arguments"]

                        token = delta.get("content")
                        if not token:
                            continue

                        tag_buf += token
                        while tag_buf:
                            if hidden_tag is None:
                                i_think = tag_buf.find("<think>")
                                i_tool = tag_buf.find("<tool_call>")
                                i_code = tag_buf.find("<tool_code>")
                                hits = [(i, k) for i, k in ((i_think, "think"), (i_tool, "tool_call"), (i_code, "tool_code")) if i != -1]
                                if hits:
                                    idx, kind = min(hits, key=lambda x: x[0])
                                    open_tag = f"<{kind}>"
                                    if not emit_clean(tag_buf[:idx]):
                                        stream_aborted = True
                                        break
                                    tag_buf = tag_buf[idx + len(open_tag):]
                                    hidden_tag = kind
                                    continue
                                last_lt = tag_buf.rfind("<")
                                if last_lt != -1:
                                    tail = tag_buf[last_lt:]
                                    if "<think>".startswith(tail) or "<tool_call>".startswith(tail) or "<tool_code>".startswith(tail):
                                        if not emit_clean(tag_buf[:last_lt]):
                                            stream_aborted = True
                                            break
                                        tag_buf = tail
                                        break
                                if not emit_clean(tag_buf):
                                    stream_aborted = True
                                tag_buf = ""
                                break
                            else:
                                close_tag = f"</{hidden_tag}>"
                                if close_tag in tag_buf:
                                    tag_buf = tag_buf.split(close_tag, 1)[1]
                                    hidden_tag = None
                                    continue
                                if len(tag_buf) > len(close_tag) - 1:
                                    tag_buf = tag_buf[-(len(close_tag) - 1):]
                                break
                        if stream_aborted:
                            break

                    if not stream_aborted and not cancel_event.is_set() and hidden_tag is None and tag_buf:
                        emit_clean(tag_buf)
                        tag_buf = ""

                if tool_calls_by_idx and round_idx < 5 and not cancel_event.is_set():
                    assembled = [tool_calls_by_idx[i] for i in sorted(tool_calls_by_idx)]
                    self._run_tool_calls(assembled, messages, emit_fn=safe_emit, emitted_elements=emitted_elements)
                    continue
                break

            if speak and not cancel_event.is_set() and sent_buf.strip():
                if re.search(r"[A-Za-z0-9]", sent_buf):
                    tts_q.put((batch_seq, sent_buf.strip()))
                    batch_seq += 1

            if (
                "weather" not in emitted_elements
                and not cancel_event.is_set()
                and re.search(
                    r"\b(weather|temperature|forecast|rain|raining|sunny|cloudy|humid|degrees|cold outside|hot outside)\b",
                    prompt,
                    re.I,
                )
            ):
                try:
                    with self._lock:
                        cached_w = self._last_weather if (self._last_weather and (time.monotonic() - self._last_weather_ts) <= 300.0) else None
                    wres = cached_w or self._fetch_weather("Weingarten")
                    if wres and wres.get("ok"):
                        with self._lock:
                            self._last_weather = wres
                            self._last_weather_ts = time.monotonic()
                        safe_emit({
                            "type": "ui_element",
                            "element": "weather",
                            "data": self._weather_ui_payload(wres),
                        })
                except Exception as exc:
                    self.get_logger().warning(f"Weather fallback emit failed: {exc}")
        finally:
            if tts_thread is not None:
                tts_q.put(None)
                tts_thread.join(timeout=45.0)

        if cancel_event.is_set():
            return

        full_text = _strip_think_tags("".join(full_parts))
        if full_text:
            self._append_chat_history(prompt, full_text)
            self._publish_response(str(uuid.uuid4())[:8], True, full_text, recognized, time.monotonic() - t0, None)
        safe_emit({
            "type": "done",
            "text": full_text,
            "recognized": recognized,
            "latency_s": round(time.monotonic() - t0, 2),
        })

    def _start_stream_server(self):
        node = self
        kiosk_cache = {}
        kiosk_cache_lock = threading.Lock()

        def build_kiosk_card(kind: str) -> dict:
            k = (kind or "weather").strip().lower()
            now_m = time.monotonic()
            if k in ("weather", "transit"):
                with kiosk_cache_lock:
                    cached = kiosk_cache.get(k)
                    if cached and (now_m - cached[0]) < 15.0:
                        return cached[1]
            if k == "weather":
                res = node._execute_tool("get_weather", {})
                if not res.get("ok"):
                    return {"ok": False, "error": res.get("error") or "Weather unavailable"}
                out = {"ok": True, "element": "weather", "data": node._weather_ui_payload(res)}
                with kiosk_cache_lock:
                    kiosk_cache[k] = (now_m, out)
                return out
            if k == "lab":
                res = node._execute_tool("get_lab_status", {})
                if not res.get("ok"):
                    return {"ok": False, "error": res.get("error") or "Lab status unavailable"}
                pi = res.get("pi") or {}
                pc_on = bool(res.get("pc_online"))
                temp = pi.get("cpu_temp_c")
                mt = pi.get("mem_total_mb") or 0
                ma = pi.get("mem_available_mb")
                ram_pct = round(100.0 * (1.0 - (ma / mt))) if (mt > 0 and ma is not None) else None
                t_str = f"{round(temp)}°C" if temp is not None else "PI OK"
                return {
                    "ok": True,
                    "element": "lab",
                    "data": {
                        "hero": f"{t_str} · {'PC ON' if pc_on else 'PC OFF'}",
                        "sub": f"RAM {ram_pct if ram_pct is not None else '--'}% · AMBRO_PC {'ONLINE' if pc_on else 'OFFLINE'}",
                    },
                }
            if k == "transit":
                res = node._execute_tool("get_transit_departures", {})
                if not res.get("ok"):
                    return {"ok": False, "error": res.get("error") or "Transit unavailable"}
                short_stop = (res.get("stop") or "Weingarten Post").split(",", 1)[-1].strip()
                deps = res.get("departures") or []
                if deps:
                    top = deps[0]
                    data = {
                        "stop": short_stop,
                        "line": top.get("line"),
                        "destination": top.get("destination"),
                        "in_minutes": top.get("in_minutes"),
                        "delay_min": top.get("delay_min"),
                    }
                else:
                    data = {
                        "stop": short_stop,
                        "line": "BODO",
                        "destination": "NO UPCOMING",
                        "in_minutes": 0,
                        "delay_min": 0,
                    }
                out = {"ok": True, "element": "transit", "data": data}
                with kiosk_cache_lock:
                    kiosk_cache[k] = (now_m, out)
                return out
            if k == "agenda":
                res = node._execute_tool("get_agenda", {"day": "today"})
                if not res.get("ok"):
                    return {"ok": False, "error": res.get("error") or "Agenda unavailable"}
                evs = res.get("events") or []
                tks = res.get("open_todos") or []
                hero = f"{evs[0]['time']} {evs[0]['title'][:12]}".upper() if evs else f"{len(tks)} TASKS"
                sub = f"{len(evs)} EVENTS · {len(tks)} OPEN ITEMS"
                return {
                    "ok": True,
                    "element": "agenda",
                    "data": {"events_count": len(evs), "tasks_count": len(tks), "hero": hero, "sub": sub},
                }
            if k == "watchdog":
                res = node._execute_tool("set_room_mode", {"mode": getattr(node, "_room_mode", "normal")})
                if not res.get("ok"):
                    return {"ok": False, "error": res.get("error") or "Room status unavailable"}
                return {
                    "ok": True,
                    "element": "watchdog",
                    "data": {
                        "mode": res.get("mode", "normal"),
                        "armed": bool(res.get("armed", False)),
                        "auto_light": bool(res.get("auto_light", False)),
                        "idle_minutes": res.get("idle_minutes", 15),
                        "guest_count": res.get("guest_count", 0),
                    },
                }
            return {"ok": False, "error": f"Unknown kiosk card '{kind}'"}

        class StreamHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):
                pass

            def _send_json_obj(self, status_code: int, obj: dict):
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(status_code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                route = self.path.split("?", 1)[0]
                qs = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
                if route == "/history":
                    with node._history_lock:
                        msgs = [{"role": r, "content": c} for r, c in node._history]
                    self._send_json_obj(HTTPStatus.OK, {"messages": msgs})
                    return
                if route == "/events":
                    try:
                        after_id = int((qs.get("after") or ["0"])[0])
                    except Exception:
                        after_id = 0
                    with node._events_lock:
                        evs = [e for e in node._events if e["id"] > after_id]
                        latest_id = node._event_seq
                    self._send_json_obj(HTTPStatus.OK, {"latest_id": latest_id, "events": evs})
                    return
                if route == "/kiosk_card":
                    kind = (qs.get("kind") or ["weather"])[0]
                    try:
                        self._send_json_obj(HTTPStatus.OK, build_kiosk_card(kind))
                    except Exception as exc:
                        self._send_json_obj(HTTPStatus.OK, {"ok": False, "error": str(exc)})
                    return
                self.send_response(HTTPStatus.NOT_FOUND)
                self.end_headers()

            def do_POST(self):
                route = self.path.split("?", 1)[0]
                if route == "/kiosk_action":
                    try:
                        length = int(self.headers.get("Content-Length", "0"))
                        payload = json.loads(self.rfile.read(min(length, 16384)).decode("utf-8"))
                        act = str(payload.get("action") or "").strip().lower()
                        name = str(payload.get("name") or "").strip().lower()
                    except Exception:
                        self._send_json_obj(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON body"})
                        return
                    try:
                        if act == "toggle_light":
                            res = node._execute_tool("smart_home_control", {"device": "bedroom light", "action": "toggle"})
                            msg = "Bedroom light toggled" if res.get("ok") else (res.get("error") or "Light toggle failed")
                            self._send_json_obj(HTTPStatus.OK, {"ok": bool(res.get("ok")), "message": msg, "result": res})
                            return
                        if act in ("toggle_camera", "stop_camera", "start_camera", "camera_status"):
                            cam_map = {
                                "toggle_camera": "toggle",
                                "stop_camera": "stop",
                                "start_camera": "start",
                                "camera_status": "status",
                            }
                            res = node._control_cameras(cam_map[act])
                            msg = res.get("message") or res.get("error") or "Done"
                            self._send_json_obj(
                                HTTPStatus.OK,
                                {
                                    "ok": bool(res.get("ok")),
                                    "camera_active": bool(res.get("camera_active")),
                                    "message": msg,
                                    "result": res,
                                },
                            )
                            return
                        if act == "routine":
                            if name not in ("focus", "goodnight", "wakeup"):
                                self._send_json_obj(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid routine"})
                                return
                            res = node._execute_tool("run_routine", {"name": name})
                            msg = f"{name.title()} routine started" if res.get("ok") else (res.get("error") or "Routine failed")
                            self._send_json_obj(HTTPStatus.OK, {"ok": bool(res.get("ok")), "message": msg, "result": res})
                            return
                        self._send_json_obj(HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"Unknown action '{act}'"})
                    except Exception as exc:
                        self._send_json_obj(HTTPStatus.OK, {"ok": False, "error": str(exc)})
                    return

                if route != "/chat_stream":
                    self.send_response(HTTPStatus.NOT_FOUND)
                    self.end_headers()
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(min(length, 65536)).decode("utf-8"))
                    prompt = str(payload.get("text") or "").strip()
                    speak = bool(payload.get("speak", True))
                    voice = payload.get("voice")
                except Exception:
                    self.send_response(HTTPStatus.BAD_REQUEST)
                    self.end_headers()
                    return
                if not prompt:
                    self.send_response(HTTPStatus.BAD_REQUEST)
                    self.end_headers()
                    return

                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()

                def emit(obj):
                    line = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
                    self.wfile.write(line)
                    self.wfile.flush()

                try:
                    node._stream_lm_studio(prompt, speak, voice, emit)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return
                except Exception as exc:
                    node.get_logger().error(f"Stream request failed: {exc}")
                    try:
                        emit({"type": "error", "error": str(exc)})
                    except OSError:
                        pass

        srv = _ReusableHTTPServer(("127.0.0.1", self.stream_port), StreamHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        return srv

    def _publish_response(self, req_id: str, ok: bool, text: str, recognized: list, latency_s: float, error):
        payload = {
            "id": req_id,
            "ok": ok,
            "model": self.lm_model,
            "text": text,
            "recognized": recognized,
            "latency_s": round(latency_s, 2),
            "error": error,
        }
        ai_msg = String()
        ai_msg.data = json.dumps(payload, ensure_ascii=False)
        if rclpy.ok():
            self.pub_ai_resp.publish(ai_msg)

        plain_msg = String()
        plain_msg.data = text if ok else f"[error] {error}"
        if rclpy.ok():
            self.pub_legacy_resp.publish(plain_msg)

    def _worker_loop(self):
        while rclpy.ok():
            try:
                req_id, prompt = self._req_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            t0 = time.monotonic()
            world_state, profile_facts, jpeg_bytes, recognized = self._snapshot_context(prompt)

            try:
                answer = self._call_lm_studio(prompt, world_state, profile_facts, jpeg_bytes)
                self._append_chat_history(prompt, answer)
                self._publish_response(req_id, True, answer, recognized, time.monotonic() - t0, None)
            except Exception as exc:
                self.get_logger().error(f"LM Studio request failed ({req_id}): {exc}")
                self._publish_response(req_id, False, "", recognized, time.monotonic() - t0, str(exc))


def main():
    rclpy.init()
    node = KinectAINode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        try:
            node._http_server.shutdown()
            node._http_server.server_close()
        except Exception:
            pass
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
