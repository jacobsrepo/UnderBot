# Project ontology

`underbot.ttl` is a small Turtle/RDF knowledge graph containing verified facts
about the UnderBot project. The station loads it through
`robot_station/project_knowledge.py` and supplies a bounded text snapshot to the
Qwen prompt served through LM Studio.

This graph helps the assistant explain relationships such as which component
runs on the Pi, which document defines ROS interfaces, and which features remain
unimplemented. It is not live robot memory, telemetry, a people database, or a
replacement for Python control logic.

Only add facts that can be verified from the repository or deployed system.
Keep credentials, personal profiles, face-recognition data, and changing sensor
values out of this file. Update `docs/KNOWLEDGE_MODEL.md` when its structure or
loading behavior changes.
