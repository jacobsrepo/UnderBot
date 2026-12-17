# EPOCH memory

This standalone folder implements all 30 tables in the [design](https://chatgpt.com/space/page_395e3855eb1481918ff81898253d498d) using its [PostgreSQL definitions](https://chatgpt.com/space/page_7685a39c16188191a3aeb2d3721b8c5f). No sample data, cleanup function, scheduled jobs or extensions are installed. Expiry timestamps alone never delete rows.

## pgAdmin

1. Connect to postgres with a role allowed to create databases. Enable Auto-commit and run 01_create_database.sql alone. Skip this step if epoch_memory already exists.
2. Refresh Databases. Open a new Query Tool on epoch_memory and run 02_create_tables.sql once. The transaction stops on existing schema names. If it fails, run ROLLBACK and inspect the conflict.
3. Run 03_verify.sql in epoch_memory. Expect 30 rows, all columns_match true and row_count zero before ingestion. Refresh Schemas and expand each schema's Tables. Column descriptions appear in object properties.

Use only the scripts in this subfolder. The parent folder contains a separate UnderBot project. No connection to existing identity or telemetry tables is required.

## Tables

| Dataset | Columns | Stage |
|---|---:|---|
| interaction.conversations | 11 | Core |
| interaction.instructions | 10 | Core |
| execution.tasks | 12 | Core |
| execution.action_history | 13 | Core |
| execution.failures | 10 | Core |
| perception.object_observations | 17 | Core |
| spatial.pose_history | 13 | Core |
| system.power_history | 11 | Core |
| system.fault_history | 11 | Core |
| experience.episodes | 14 | Core |
| perception.sound_events | 9 | Optional |
| perception.human_observations | 11 | Optional |
| spatial.dynamic_obstacles | 13 | Optional |
| spatial.location_visits | 8 | Optional |
| spatial.map_changes | 13 | Optional |
| cognition.goals | 8 | Optional |
| cognition.decisions | 9 | Optional |
| cognition.hypotheses | 9 | Optional |
| system.motor_health | 8 | Optional |
| system.servo_health | 9 | Optional |
| system.compute_health | 9 | Optional |
| system.sensor_health | 9 | Optional |
| system.energy_consumption | 9 | Optional |
| system.safety_events | 9 | Optional |
| fleet.robot_status | 8 | Optional |
| fleet.shared_observations | 8 | Optional |
| fleet.task_assignments | 9 | Optional |
| fleet.auction_bids | 9 | Optional |
| fleet.path_reservations | 9 | Optional |
| fleet.communication_history | 9 | Optional |
