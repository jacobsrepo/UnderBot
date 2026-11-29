# Team access to the UnderBot dashboard

The complete fleet dashboard is shared over the private Tailscale network. The
launcher binds Foxglove Bridge to this workstation's Tailscale IPv4 address, so
the bridge is not reachable from the public internet or the ordinary LAN.

Start the full runtime on the workstation:

```powershell
powershell -ExecutionPolicy Bypass -File robot_station/start-fleet-live.ps1
```

The same command is available as `tools/windows/launchers/Open UnderBot Team
Dashboard.cmd`. Run `tools/windows/configure-team-dashboard.ps1` as needed to
recreate the restricted Windows firewall rule after the Tailscale address or ROS
installation changes.

Teammates must be members of the same Tailscale network. After installing
Tailscale and Foxglove Desktop, open:

```text
foxglove://open?ds=foxglove-websocket&ds.url=ws://100.97.53.70:8767
```

In Foxglove, select the organization layout named `underbot-fleet-layout`. An
exported fallback is kept at `navigation/underbot-fleet-layout.json`.

The custom controls extension must be installed once on each developer
workstation. Either install the packaged
`robot-station-extension/underbot.robot-station-extension-0.1.0.foxe`, or build
and install it from a repository checkout:

```powershell
cd robot-station-extension
npm.cmd install
npm.cmd run local-install
```

Foxglove organization extension publishing and hosted Remote Access require a
plan upgrade for this organization.

Tailscale membership is the access control: there is no shared dashboard
password to distribute. Remove a person from the tailnet to revoke their access.
The workstation must be online with the launcher running for teammates to
connect.

The bridge accepts client publications only on the command request topics in
`robot_station/bridge.yaml`. These controls operate the current simulation;
physical hardware forwarding remains disabled.
