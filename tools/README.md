# Development tools

This folder contains operator and developer utilities rather than robot runtime
components.

| Path | Purpose |
| --- | --- |
| `diagnostics/` | Read-only or bounded checks for live ROS, navigation, AI, and perception streams |
| `windows/` | Windows launchers, the shared ROS/Pixi environment, and deployment helpers |
| `verify_consolidation.py` | Checks repository organization after cleanup |

Read a script before running it. Some diagnostics assume local paths, ROS
domains, Tailscale addresses, or services from the maintainer's workstation.
Diagnostic success confirms the behavior named by that script; it does not
certify physical robot safety.

From the repository root, run the general tracked-file and Python syntax check
with:

```powershell
python tools\verify_consolidation.py
```
