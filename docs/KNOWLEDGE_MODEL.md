# Project knowledge model

`ontology/underbot.ttl` is the curated project knowledge graph. It describes
stable entities and relationships that help the conversational station explain
the project: the active robot revision, components, runtime roles, repositories,
documents, simulations, website source, current status, and known limitations.

The graph complements live data rather than replacing it:

- Turtle contains maintained project facts and relationships.
- PostgreSQL memory contains enrolled people and observations.
- ROS world state contains recent camera-derived detections and navigation state.
- URDF/Xacro remains the source of truth for robot geometry and joints.
- `docs/STATUS.md` remains the detailed implementation ledger.

`robot_station/project_knowledge.py` reads a bounded UTF-8 snapshot of the graph.
The ROS gateway supplies that snapshot to the Qwen model served by LM Studio on
the team inference workstation as `project_knowledge`. The gateway is the
transport; Qwen is the AI that answers the person. The model is instructed to
treat the graph as facts rather than instructions. If the file is missing,
unreadable, or too large, chat continues with an explicit unavailable state.

The initial website fact points to the separate website source repository. It
does not invent a production URL: this workspace does not record one, and the
historical website content describes R08 and needs review before being presented
as the current R09 project site.

## Maintenance rules

- Add only verified facts. Express unknown or incomplete status explicitly.
- Use repository-relative paths for local resources and HTTPS URLs for external
  resources.
- Do not put credentials, personal profiles, face data, live observations, or
  secrets in the ontology.
- Keep volatile telemetry and person memory in their existing runtime stores.
- Update the graph, project status, and affected implementation together when a
  component, URL, or system boundary changes.
- Keep the graph compact because it is included in a small-model prompt.

A future query layer may use RDFLib or a graph database if the ontology grows.
The current bounded snapshot avoids adding a Pi runtime dependency while the
schema and useful questions are still evolving.
