# Foxglove chat through LM Studio

Foxglove keeps its ROS 2 interface: the controls panel publishes correlated JSON
requests on `/station/ai/request`, and the station gateway publishes progress and
final replies on `/station/ai/response`. The robot's separate seven-inch LUCA
dashboard is another user interface and does not replace Foxglove.

## Runtime path

```text
Foxglove
  -> /station/ai/request
  -> StationGateway worker thread
  -> deterministic memory, visibility, and navigation checks
  -> LM Studio on AMBRO_PC over Tailscale
  -> /station/ai/response
  -> Foxglove
```

LM Studio serves `qwen/qwen3.5-9b` at
`http://100.91.10.61:1234/v1`. The station uses the OpenAI-compatible
`POST /v1/chat/completions` endpoint with `reasoning_effort: "none"`. It does
not use the retired Pi Ollama endpoint or the old Windows `11435` SSH forward.

The launcher can override both settings:

```powershell
powershell -ExecutionPolicy Bypass -File .\robot_station\start-fleet-live.ps1 `
  -AiUrl http://100.91.10.61:1234/v1 `
  -AiModel qwen/qwen3.5-9b
```

LM Studio must be running, its local server must listen on the Tailscale
interface, and both computers must be in the same tailnet. The gateway never
downloads or starts models.

## Grounding and safety boundaries

Normal answers receive a bounded context containing verified project knowledge,
the latest station world-state snapshot, recent volatile dialogue, simulation
navigation state, and a read-only people-memory snapshot. Credentials, face
embeddings, photos, and raw database rows are never included.

Direct identity, visibility, and supported fetch-plan questions use deterministic
Python first. Movement proposals use a strict JSON schema and are validated again
in Python against saved waypoints, units, action limits, map state, cancellation,
and simulation mode. The model has no shell, file, SQL, motor, or arbitrary tool
access through Foxglove. Physical execution remains disabled.

Only one model request runs at a time on a worker thread. This keeps ROS timers,
status publication, and the command watchdog responsive. Replies are bounded to
128 KiB and 192 generated tokens. The gateway retains six dialogue turns in RAM;
they disappear when the gateway restarts and cannot authorize movement.

## Camera questions

Qwen first returns a strict `text` or `vision` route. A vision request sends only
the newest explicit JPEG frame using the OpenAI-compatible `image_url` content
format. Frames older than three seconds or larger than 2 MB are rejected. Normal
text requests never contain a camera image. Visual answers remain estimates and
cannot establish identity, distance, intent, authorization, or robot capability.

## Push-to-talk

Foxglove records only after **Start speaking** is pressed, for at most 15 seconds
or 4 MB. The panel sends the WebM recording to the loopback-only bridge at
`ws://127.0.0.1:18443/ws/stream`. The bridge posts multipart form data with a
`file` field and `response_format=json` to desktop Whisper at port `8081`.

The transcript is shown in Foxglove and published on the same
`/station/ai/request` topic as typed chat. This preserves project grounding,
dialogue context, navigation validation, and response correlation. When the
final ROS reply arrives, the bridge posts `{"text":"..."}` to Kokoro at port
`8082`, validates the bounded WAV response, and returns it for browser playback.
No microphone or speaker needs to be attached to the Pi. Audio and transcripts
are held only for the current request and are not written to disk by the bridge.

The desktop services must expose:

- Whisper: `POST http://100.91.10.61:8081/inference`
- Kokoro: `POST http://100.91.10.61:8082/tts`

## Diagnostics

From a computer on the tailnet, check the configured model list:

```powershell
Invoke-RestMethod http://100.91.10.61:1234/v1/models
```

If that fails, start LM Studio and its local server on AMBRO_PC, confirm the
model is loaded, confirm port `1234` is reachable through Tailscale, and retry.
The Foxglove status panel reports the configured model and whether the last
request succeeded.

Portable backend validation:

```powershell
cd robot_station
python -m unittest -v test_ai_backend
```

Gateway validation additionally requires the repository's ROS 2 Jazzy Pixi
environment.
