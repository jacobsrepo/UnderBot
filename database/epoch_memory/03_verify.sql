-- Query Tool on epoch_memory. Each row should report true and 0 after initial setup.
WITH inventory (dataset, expected_columns, actual_columns, row_count) AS (
    SELECT 'interaction.conversations', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'session_id', 'conversation_id', 'speaker_role', 'speaker_token', 'message_text', 'language_code', 'confidence'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'interaction.conversations'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM interaction.conversations
    UNION ALL
    SELECT 'interaction.instructions', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'message_id', 'intent', 'parameters', 'priority', 'status', 'valid_from'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'interaction.instructions'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM interaction.instructions
    UNION ALL
    SELECT 'execution.tasks', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'instruction_id', 'goal', 'priority', 'status', 'progress_pct', 'started_at', 'finished_at', 'result_summary'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'execution.tasks'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM execution.tasks
    UNION ALL
    SELECT 'execution.action_history', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'task_id', 'step_no', 'attempt_no', 'action_name', 'parameters', 'status', 'started_at', 'finished_at', 'result'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'execution.action_history'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM execution.action_history
    UNION ALL
    SELECT 'execution.failures', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'task_id', 'action_id', 'error_code', 'suspected_cause', 'recovery_action', 'recovery_result'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'execution.failures'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM execution.failures
    UNION ALL
    SELECT 'perception.object_observations', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'session_id', 'track_id', 'object_class', 'colour', 'support_surface', 'room', 'map_id', 'frame_id', 'x_m', 'y_m', 'z_m', 'confidence', 'sensor_id'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'perception.object_observations'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM perception.object_observations
    UNION ALL
    SELECT 'spatial.pose_history', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'session_id', 'map_id', 'frame_id', 'x_m', 'y_m', 'z_m', 'yaw_rad', 'covariance', 'room'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'spatial.pose_history'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM spatial.pose_history
    UNION ALL
    SELECT 'system.power_history', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'rail_name', 'voltage_v', 'current_a', 'power_w', 'soc_pct', 'soc_source', 'task_id'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'system.power_history'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM system.power_history
    UNION ALL
    SELECT 'system.fault_history', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'component', 'fault_code', 'severity', 'details', 'resolved_at', 'archived_at', 'task_id'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'system.fault_history'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM system.fault_history
    UNION ALL
    SELECT 'experience.episodes', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'task_id', 'event_type', 'summary', 'room', 'importance', 'confidence', 'source_refs', 'embedding_model', 'embedding', 'consolidated_at'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'experience.episodes'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM experience.episodes
    UNION ALL
    SELECT 'perception.sound_events', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'sound_type', 'bearing_rad', 'frame_id', 'duration_ms', 'confidence'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'perception.sound_events'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM perception.sound_events
    UNION ALL
    SELECT 'perception.human_observations', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'session_id', 'person_track_id', 'activity', 'posture', 'distance_m', 'room', 'confidence'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'perception.human_observations'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM perception.human_observations
    UNION ALL
    SELECT 'spatial.dynamic_obstacles', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'track_id', 'object_class', 'map_id', 'frame_id', 'x_m', 'y_m', 'z_m', 'radius_m', 'last_seen_at'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'spatial.dynamic_obstacles'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM spatial.dynamic_obstacles
    UNION ALL
    SELECT 'spatial.location_visits', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'map_id', 'room', 'entered_at', 'exited_at'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'spatial.location_visits'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM spatial.location_visits
    UNION ALL
    SELECT 'spatial.map_changes', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'change_type', 'map_id', 'frame_id', 'x_m', 'y_m', 'z_m', 'before_state', 'after_state', 'confidence'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'spatial.map_changes'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM spatial.map_changes
    UNION ALL
    SELECT 'cognition.goals', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'objective', 'priority', 'status', 'task_id'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'cognition.goals'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM cognition.goals
    UNION ALL
    SELECT 'cognition.decisions', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'task_id', 'decision', 'reason_code', 'evidence_refs', 'outcome'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'cognition.decisions'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM cognition.decisions
    UNION ALL
    SELECT 'cognition.hypotheses', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'claim', 'confidence', 'status', 'evidence_refs', 'verified_at'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'cognition.hypotheses'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM cognition.hypotheses
    UNION ALL
    SELECT 'system.motor_health', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'device_id', 'rpm', 'current_a', 'temperature_c'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'system.motor_health'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM system.motor_health
    UNION ALL
    SELECT 'system.servo_health', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'device_id', 'position_rad', 'load_raw', 'temperature_c', 'error_code'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'system.servo_health'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM system.servo_health
    UNION ALL
    SELECT 'system.compute_health', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'device_id', 'cpu_pct', 'ram_used_mb', 'temperature_c', 'accelerator_pct'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'system.compute_health'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM system.compute_health
    UNION ALL
    SELECT 'system.sensor_health', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'device_id', 'rate_hz', 'dropout_pct', 'error_count', 'status'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'system.sensor_health'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM system.sensor_health
    UNION ALL
    SELECT 'system.energy_consumption', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'task_id', 'start_at', 'end_at', 'energy_wh', 'quality'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'system.energy_consumption'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM system.energy_consumption
    UNION ALL
    SELECT 'system.safety_events', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'event_type', 'trigger_source', 'response', 'cleared_at', 'archived_at'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'system.safety_events'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM system.safety_events
    UNION ALL
    SELECT 'fleet.robot_status', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'robot_id', 'battery_pct', 'room', 'state'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'fleet.robot_status'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM fleet.robot_status
    UNION ALL
    SELECT 'fleet.shared_observations', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'robot_id', 'observation', 'room', 'confidence'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'fleet.shared_observations'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM fleet.shared_observations
    UNION ALL
    SELECT 'fleet.task_assignments', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'robot_id', 'mission_id', 'status', 'assigned_at', 'task_id'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'fleet.task_assignments'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM fleet.task_assignments
    UNION ALL
    SELECT 'fleet.auction_bids', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'robot_id', 'auction_id', 'mission_id', 'cost', 'cost_unit'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'fleet.auction_bids'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM fleet.auction_bids
    UNION ALL
    SELECT 'fleet.path_reservations', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'robot_id', 'map_id', 'cell_id', 'starts_at', 'ends_at'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'fleet.path_reservations'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM fleet.path_reservations
    UNION ALL
    SELECT 'fleet.communication_history', ARRAY['id', 'recorded_at', 'source_node', 'expires_at', 'robot_id', 'message_id', 'direction', 'topic', 'delivery_status'],
           ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = 'fleet.communication_history'::regclass
                 AND attnum > 0 AND NOT attisdropped ORDER BY attnum),
           count(*) FROM fleet.communication_history
)
SELECT dataset, cardinality(actual_columns) AS column_count,
       expected_columns = actual_columns AS columns_match, row_count
FROM inventory ORDER BY dataset;
