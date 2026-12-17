-- EPOCH v1. Run once in a new epoch_memory database. No extensions required.

BEGIN;
DO $guard$
BEGIN
    IF current_database() <> 'epoch_memory' THEN
        RAISE EXCEPTION 'Open a new Query Tool connected to epoch_memory.';
    END IF;
END
$guard$;

CREATE SCHEMA interaction;

-- dialogue_node | One row per utterance. Retrieve the last six turns for this session and conversation.
CREATE TABLE interaction.conversations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '24 hours'),
    session_id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    speaker_role text NOT NULL,
    speaker_token text,
    message_text text NOT NULL,
    language_code text,
    confidence real CHECK (confidence BETWEEN 0 AND 1)
);
CREATE INDEX ON interaction.conversations (expires_at);

-- intent_node | One interpreted request or restriction. Set expires_at to its deadline or after cancellation. Check restrictions before planning.
CREATE TABLE interaction.instructions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz,
    message_id uuid REFERENCES interaction.conversations ON DELETE SET NULL,
    intent text NOT NULL,
    parameters jsonb,
    priority smallint,
    status text NOT NULL,
    valid_from timestamptz DEFAULT now()
);
CREATE INDEX ON interaction.instructions (expires_at);

CREATE SCHEMA execution;

-- task_planner | One mission. Update status and progress. Set finished_at and expiry seven days after closure. Reconcile open missions with live state after reboot.
CREATE TABLE execution.tasks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz,
    instruction_id uuid REFERENCES interaction.instructions ON DELETE SET NULL,
    goal text NOT NULL,
    priority smallint,
    status text NOT NULL,
    progress_pct real CHECK (progress_pct BETWEEN 0 AND 100),
    started_at timestamptz,
    finished_at timestamptz,
    result_summary text
);
CREATE INDEX ON execution.tasks (expires_at);

-- action_executor | One row per attempt. Update on result. Set expiry three days from completion.
CREATE TABLE execution.action_history (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '3 days'),
    task_id uuid NOT NULL REFERENCES execution.tasks ON DELETE CASCADE,
    step_no integer NOT NULL,
    attempt_no integer NOT NULL,
    action_name text NOT NULL,
    parameters jsonb,
    status text NOT NULL,
    started_at timestamptz,
    finished_at timestamptz,
    result jsonb
);
CREATE INDEX ON execution.action_history (expires_at);

-- action_executor | Record each failed attempt with a possible cause. Count by task and error before retrying.
CREATE TABLE execution.failures (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '7 days'),
    task_id uuid REFERENCES execution.tasks ON DELETE SET NULL,
    action_id uuid REFERENCES execution.action_history ON DELETE SET NULL,
    error_code text NOT NULL,
    suspected_cause text,
    recovery_action text,
    recovery_result text
);
CREATE INDEX ON execution.failures (expires_at);

CREATE SCHEMA perception;

-- object_tracker | Write at first sight, on movement or support change and periodically while visible. Use the latest sighting as a search hint.
CREATE TABLE perception.object_observations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '48 hours'),
    session_id uuid NOT NULL,
    track_id text NOT NULL,
    object_class text NOT NULL,
    colour text,
    support_surface text,
    room text,
    map_id text,
    frame_id text,
    x_m real,
    y_m real,
    z_m real,
    confidence real CHECK (confidence BETWEEN 0 AND 1),
    sensor_id text
);
CREATE INDEX ON perception.object_observations (expires_at);

CREATE SCHEMA spatial;

-- localisation_node | Sample the map pose at 1 Hz. Use for route replay. Store covariance in ROS row-major order.
CREATE TABLE spatial.pose_history (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '24 hours'),
    session_id uuid NOT NULL,
    map_id text,
    frame_id text,
    x_m real,
    y_m real,
    z_m real,
    yaw_rad real,
    covariance double precision[],
    room text
);
CREATE INDEX ON spatial.pose_history (expires_at);

CREATE SCHEMA system;

-- stm32_bridge | Sample every five seconds. Use positive current for discharge. Leave SOC null without a valid estimate.
CREATE TABLE system.power_history (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '7 days'),
    rail_name text NOT NULL,
    voltage_v real NOT NULL,
    current_a real NOT NULL,
    power_w real GENERATED ALWAYS AS (voltage_v * current_a) STORED,
    soc_pct real CHECK (soc_pct BETWEEN 0 AND 100),
    soc_source text,
    task_id uuid REFERENCES execution.tasks ON DELETE SET NULL
);
CREATE INDEX ON system.power_history (expires_at);

-- diagnostics_node | Write on fault transitions. Expire resolved routine faults after seven days. Keep critical faults until reviewed and archived.
CREATE TABLE system.fault_history (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz,
    component text NOT NULL,
    fault_code text NOT NULL,
    severity text NOT NULL,
    details jsonb,
    resolved_at timestamptz,
    archived_at timestamptz,
    task_id uuid REFERENCES execution.tasks ON DELETE SET NULL
);
CREATE INDEX ON system.fault_history (expires_at);

CREATE SCHEMA experience;

-- episode_builder | Summarise outcomes with source IDs. Redact personal data. Only promote selected summaries. Embeddings are optional float arrays until a model is chosen.
CREATE TABLE experience.episodes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '7 days'),
    task_id uuid REFERENCES execution.tasks ON DELETE SET NULL,
    event_type text NOT NULL,
    summary text NOT NULL,
    room text,
    importance real CHECK (importance BETWEEN 0 AND 1),
    confidence real CHECK (confidence BETWEEN 0 AND 1),
    source_refs jsonb,
    embedding_model text,
    embedding real[],
    consolidated_at timestamptz
);
CREATE INDEX ON experience.episodes (expires_at);

-- audio_node | Write one detected event. Leave bearing empty without a calibrated direction estimate.
CREATE TABLE perception.sound_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '24 hours'),
    sound_type text NOT NULL,
    bearing_rad real,
    frame_id text,
    duration_ms integer,
    confidence real CHECK (confidence BETWEEN 0 AND 1)
);
CREATE INDEX ON perception.sound_events (expires_at);

-- pose_detector | Store anonymous activity changes only when needed.
CREATE TABLE perception.human_observations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '1 hour'),
    session_id uuid NOT NULL,
    person_track_id text NOT NULL,
    activity text,
    posture text,
    distance_m real,
    room text,
    confidence real CHECK (confidence BETWEEN 0 AND 1)
);
CREATE INDEX ON perception.human_observations (expires_at);

-- obstacle_tracker | Refresh expiry on new observations. Use only for historical context.
CREATE TABLE spatial.dynamic_obstacles (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '30 seconds'),
    track_id text,
    object_class text,
    map_id text,
    frame_id text,
    x_m real,
    y_m real,
    z_m real,
    radius_m real,
    last_seen_at timestamptz
);
CREATE INDEX ON spatial.dynamic_obstacles (expires_at);

-- room_tracker | Record room transitions. Close the prior visit on exit.
CREATE TABLE spatial.location_visits (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '48 hours'),
    map_id text,
    room text NOT NULL,
    entered_at timestamptz NOT NULL,
    exited_at timestamptz
);
CREATE INDEX ON spatial.location_visits (expires_at);

-- map_monitor | Log confirmed changes to doors or furniture.
CREATE TABLE spatial.map_changes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '7 days'),
    change_type text,
    map_id text,
    frame_id text,
    x_m real,
    y_m real,
    z_m real,
    before_state jsonb,
    after_state jsonb,
    confidence real CHECK (confidence BETWEEN 0 AND 1)
);
CREATE INDEX ON spatial.map_changes (expires_at);

CREATE SCHEMA cognition;

-- task_planner | Track candidate objectives before scheduling. Active work belongs in tasks.
CREATE TABLE cognition.goals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '7 days'),
    objective text NOT NULL,
    priority smallint,
    status text,
    task_id uuid REFERENCES execution.tasks ON DELETE SET NULL
);
CREATE INDEX ON cognition.goals (expires_at);

-- task_planner | Store selected action, policy and observed outcome for debugging.
CREATE TABLE cognition.decisions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '7 days'),
    task_id uuid REFERENCES execution.tasks ON DELETE SET NULL,
    decision text NOT NULL,
    reason_code text,
    evidence_refs jsonb,
    outcome text
);
CREATE INDEX ON cognition.decisions (expires_at);

-- context_node | Keep uncertain claims separate. Verify before acting.
CREATE TABLE cognition.hypotheses (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '1 hour'),
    claim text NOT NULL,
    confidence real CHECK (confidence BETWEEN 0 AND 1),
    status text,
    evidence_refs jsonb,
    verified_at timestamptz
);
CREATE INDEX ON cognition.hypotheses (expires_at);

-- diagnostics_node | Record 10-second aggregates per device. Leave unsupported metrics null.
CREATE TABLE system.motor_health (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '24 hours'),
    device_id text NOT NULL,
    rpm real,
    current_a real,
    temperature_c real
);
CREATE INDEX ON system.motor_health (expires_at);

-- diagnostics_node | Record 10-second aggregates per device. Leave unsupported metrics null.
CREATE TABLE system.servo_health (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '24 hours'),
    device_id text NOT NULL,
    position_rad real,
    load_raw integer,
    temperature_c real,
    error_code text
);
CREATE INDEX ON system.servo_health (expires_at);

-- diagnostics_node | Record 10-second aggregates per device. Leave unsupported metrics null.
CREATE TABLE system.compute_health (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '24 hours'),
    device_id text NOT NULL,
    cpu_pct real,
    ram_used_mb real,
    temperature_c real,
    accelerator_pct real
);
CREATE INDEX ON system.compute_health (expires_at);

-- diagnostics_node | Record 10-second aggregates per device. Leave unsupported metrics null.
CREATE TABLE system.sensor_health (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '24 hours'),
    device_id text NOT NULL,
    rate_hz real,
    dropout_pct real,
    error_count integer,
    status text
);
CREATE INDEX ON system.sensor_health (expires_at);

-- energy_node | Integrate battery power over each task window. Flag gaps and overlapping tasks.
CREATE TABLE system.energy_consumption (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '7 days'),
    task_id uuid REFERENCES execution.tasks ON DELETE SET NULL,
    start_at timestamptz,
    end_at timestamptz,
    energy_wh real,
    quality text
);
CREATE INDEX ON system.energy_consumption (expires_at);

-- safety_monitor | Audit stops and resets after the controller acts. Set expiry after review and archive.
CREATE TABLE system.safety_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz,
    event_type text NOT NULL,
    trigger_source text,
    response text,
    cleared_at timestamptz,
    archived_at timestamptz
);
CREATE INDEX ON system.safety_events (expires_at);

CREATE SCHEMA fleet;

-- fleet_bridge | Keep the latest heartbeat per robot.
CREATE TABLE fleet.robot_status (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '30 seconds'),
    robot_id text NOT NULL,
    battery_pct real,
    room text,
    state text
);
CREATE INDEX ON fleet.robot_status (expires_at);

-- fleet_bridge | Keep peer reports distinct from local measurements.
CREATE TABLE fleet.shared_observations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '1 hour'),
    robot_id text NOT NULL,
    observation text,
    room text,
    confidence real CHECK (confidence BETWEEN 0 AND 1)
);
CREATE INDEX ON fleet.shared_observations (expires_at);

-- fleet_bridge | Record scheduler decisions and acknowledgements.
CREATE TABLE fleet.task_assignments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '7 days'),
    robot_id text NOT NULL,
    mission_id uuid,
    status text,
    assigned_at timestamptz,
    task_id uuid REFERENCES execution.tasks ON DELETE SET NULL
);
CREATE INDEX ON fleet.task_assignments (expires_at);

-- fleet_bridge | Compare bids with the same cost unit.
CREATE TABLE fleet.auction_bids (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '1 hour'),
    robot_id text NOT NULL,
    auction_id uuid,
    mission_id uuid,
    cost real,
    cost_unit text
);
CREATE INDEX ON fleet.auction_bids (expires_at);

-- fleet_bridge | Set expiry to the actual end of the reservation. Check live coordination before moving.
CREATE TABLE fleet.path_reservations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '5 minutes'),
    robot_id text NOT NULL,
    map_id text,
    cell_id text,
    starts_at timestamptz,
    ends_at timestamptz
);
CREATE INDEX ON fleet.path_reservations (expires_at);

-- fleet_bridge | Log message metadata for troubleshooting.
CREATE TABLE fleet.communication_history (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    source_node text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '24 hours'),
    robot_id text NOT NULL,
    message_id uuid,
    direction text,
    topic text,
    delivery_status text
);
CREATE INDEX ON fleet.communication_history (expires_at);

CREATE INDEX ON perception.object_observations (object_class, colour, recorded_at DESC);
CREATE INDEX ON interaction.conversations (conversation_id, recorded_at DESC);
CREATE UNIQUE INDEX ON execution.action_history (task_id, step_no, attempt_no);
CREATE INDEX ON execution.failures (task_id, recorded_at DESC);
CREATE INDEX ON spatial.pose_history (recorded_at DESC);
CREATE INDEX ON system.power_history (rail_name, recorded_at DESC);
CREATE INDEX ON experience.episodes (recorded_at DESC);
CREATE INDEX ON execution.tasks (status);

COMMENT ON TABLE interaction.conversations IS 'Keep dialogue context so EPOCH can resolve follow-up requests such as “bring it here”.';
COMMENT ON COLUMN interaction.conversations.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN interaction.conversations.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN interaction.conversations.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN interaction.conversations.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN interaction.conversations.session_id IS 'Separate conversations across robot boots';
COMMENT ON COLUMN interaction.conversations.conversation_id IS 'Group turns in the same dialogue';
COMMENT ON COLUMN interaction.conversations.speaker_role IS 'Distinguish the user, assistant and system';
COMMENT ON COLUMN interaction.conversations.speaker_token IS 'Link turns to a pseudonymous speaker';
COMMENT ON COLUMN interaction.conversations.message_text IS 'Store the words spoken or generated';
COMMENT ON COLUMN interaction.conversations.language_code IS 'Select the language for interpretation and replies';
COMMENT ON COLUMN interaction.conversations.confidence IS 'Estimate transcription reliability from 0 to 1';

COMMENT ON TABLE interaction.instructions IS 'Translate each request or restriction into a form the planner can check.';
COMMENT ON COLUMN interaction.instructions.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN interaction.instructions.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN interaction.instructions.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN interaction.instructions.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN interaction.instructions.message_id IS 'Link to the originating conversations.id';
COMMENT ON COLUMN interaction.instructions.intent IS 'Name the requested operation or constraint';
COMMENT ON COLUMN interaction.instructions.parameters IS 'Store structured arguments such as object and destination';
COMMENT ON COLUMN interaction.instructions.priority IS 'Rank conflicting requests under the planning policy';
COMMENT ON COLUMN interaction.instructions.status IS 'Indicate whether the instruction applies, expired or was cancelled';
COMMENT ON COLUMN interaction.instructions.valid_from IS 'Specify when the instruction starts to apply';

COMMENT ON TABLE execution.tasks IS 'Track a mission from acceptance to completion and identify work requiring review after reboot.';
COMMENT ON COLUMN execution.tasks.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN execution.tasks.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN execution.tasks.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN execution.tasks.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN execution.tasks.instruction_id IS 'Link the mission to instructions.id';
COMMENT ON COLUMN execution.tasks.goal IS 'Describe the desired end state';
COMMENT ON COLUMN execution.tasks.priority IS 'Rank missions waiting for execution';
COMMENT ON COLUMN execution.tasks.status IS 'Show whether work is pending, running, paused or finished';
COMMENT ON COLUMN execution.tasks.progress_pct IS 'Estimate the fraction completed as a percentage';
COMMENT ON COLUMN execution.tasks.started_at IS 'Mark when execution began';
COMMENT ON COLUMN execution.tasks.finished_at IS 'Record closure time and distinguish unfinished work';
COMMENT ON COLUMN execution.tasks.result_summary IS 'Summarise the final result for the user';

COMMENT ON TABLE execution.action_history IS 'Reconstruct the exact sequence of actions and retries within one mission.';
COMMENT ON COLUMN execution.action_history.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN execution.action_history.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN execution.action_history.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN execution.action_history.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN execution.action_history.task_id IS 'Identify the parent execution.tasks.id';
COMMENT ON COLUMN execution.action_history.step_no IS 'Order steps within the mission';
COMMENT ON COLUMN execution.action_history.attempt_no IS 'Distinguish retries of the same step';
COMMENT ON COLUMN execution.action_history.action_name IS 'Name the operation, such as grasp';
COMMENT ON COLUMN execution.action_history.parameters IS 'Record inputs such as target pose or gripper position';
COMMENT ON COLUMN execution.action_history.status IS 'Track the state of this attempt';
COMMENT ON COLUMN execution.action_history.started_at IS 'Measure when this attempt began';
COMMENT ON COLUMN execution.action_history.finished_at IS 'Measure when this attempt ended';
COMMENT ON COLUMN execution.action_history.result IS 'Keep structured output returned by the executor';

COMMENT ON TABLE execution.failures IS 'Diagnose repeated errors and compare recovery strategies.';
COMMENT ON COLUMN execution.failures.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN execution.failures.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN execution.failures.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN execution.failures.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN execution.failures.task_id IS 'Group failures by mission';
COMMENT ON COLUMN execution.failures.action_id IS 'Link to the exact action_history.id that failed';
COMMENT ON COLUMN execution.failures.error_code IS 'Group similar faults by a stable code';
COMMENT ON COLUMN execution.failures.suspected_cause IS 'Record a possible explanation pending verification';
COMMENT ON COLUMN execution.failures.recovery_action IS 'Describe the corrective step attempted';
COMMENT ON COLUMN execution.failures.recovery_result IS 'Show whether recovery worked and what changed';

COMMENT ON TABLE perception.object_observations IS 'Locate a recently seen object and choose where to search first.';
COMMENT ON COLUMN perception.object_observations.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN perception.object_observations.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN perception.object_observations.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN perception.object_observations.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN perception.object_observations.session_id IS 'Scope tracker IDs to one boot';
COMMENT ON COLUMN perception.object_observations.track_id IS 'Follow the same object across frames';
COMMENT ON COLUMN perception.object_observations.object_class IS 'Identify the detected category';
COMMENT ON COLUMN perception.object_observations.colour IS 'Distinguish visually similar items';
COMMENT ON COLUMN perception.object_observations.support_surface IS 'Record what supports the object, such as a table';
COMMENT ON COLUMN perception.object_observations.room IS 'Narrow the search to a named room';
COMMENT ON COLUMN perception.object_observations.map_id IS 'Identify the map revision used for the location';
COMMENT ON COLUMN perception.object_observations.frame_id IS 'Define the coordinate system for the position';
COMMENT ON COLUMN perception.object_observations.x_m IS 'Locate the object along the X axis in metres';
COMMENT ON COLUMN perception.object_observations.y_m IS 'Locate the object along the Y axis in metres';
COMMENT ON COLUMN perception.object_observations.z_m IS 'Locate the object along the Z axis in metres';
COMMENT ON COLUMN perception.object_observations.confidence IS 'Score detection reliability from 0 to 1';
COMMENT ON COLUMN perception.object_observations.sensor_id IS 'Identify the camera or sensor that supplied the sighting';

COMMENT ON TABLE spatial.pose_history IS 'Replay EPOCH’s path and assess how reliable its location was at a given moment.';
COMMENT ON COLUMN spatial.pose_history.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN spatial.pose_history.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN spatial.pose_history.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN spatial.pose_history.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN spatial.pose_history.session_id IS 'Separate trajectories across boots';
COMMENT ON COLUMN spatial.pose_history.map_id IS 'Select the matching map revision';
COMMENT ON COLUMN spatial.pose_history.frame_id IS 'Define the reference frame for the pose';
COMMENT ON COLUMN spatial.pose_history.x_m IS 'Robot X coordinate in metres';
COMMENT ON COLUMN spatial.pose_history.y_m IS 'Robot Y coordinate in metres';
COMMENT ON COLUMN spatial.pose_history.z_m IS 'Robot Z coordinate in metres';
COMMENT ON COLUMN spatial.pose_history.yaw_rad IS 'Robot heading around the Z axis in radians';
COMMENT ON COLUMN spatial.pose_history.covariance IS 'Quantify pose uncertainty and correlations in ROS row-major order';
COMMENT ON COLUMN spatial.pose_history.room IS 'Associate the pose with a named room';

COMMENT ON TABLE system.power_history IS 'Estimate electrical load over time and correlate consumption with tasks.';
COMMENT ON COLUMN system.power_history.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN system.power_history.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN system.power_history.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN system.power_history.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN system.power_history.rail_name IS 'Identify the battery or regulated supply being sampled';
COMMENT ON COLUMN system.power_history.voltage_v IS 'Measure potential difference in volts';
COMMENT ON COLUMN system.power_history.current_a IS 'Measure current in amperes, positive for battery discharge';
COMMENT ON COLUMN system.power_history.power_w IS 'Calculate instantaneous watts from voltage times current';
COMMENT ON COLUMN system.power_history.soc_pct IS 'Record estimated battery charge as a percentage when available';
COMMENT ON COLUMN system.power_history.soc_source IS 'Identify the BMS or estimation method behind that percentage';
COMMENT ON COLUMN system.power_history.task_id IS 'Associate the reading with the active mission';

COMMENT ON TABLE system.fault_history IS 'Track hardware and software faults until resolution and preserve critical incidents for review.';
COMMENT ON COLUMN system.fault_history.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN system.fault_history.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN system.fault_history.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN system.fault_history.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN system.fault_history.component IS 'Identify the affected subsystem';
COMMENT ON COLUMN system.fault_history.fault_code IS 'Group recurrences of the same fault';
COMMENT ON COLUMN system.fault_history.severity IS 'Determine urgency and archival requirements';
COMMENT ON COLUMN system.fault_history.details IS 'Keep diagnostic readings and context in JSON';
COMMENT ON COLUMN system.fault_history.resolved_at IS 'Mark when the fault cleared';
COMMENT ON COLUMN system.fault_history.archived_at IS 'Confirm when an archive copy was made';
COMMENT ON COLUMN system.fault_history.task_id IS 'Identify the mission affected by the fault';

COMMENT ON TABLE experience.episodes IS 'Retrieve a concise account of an experience and trace it to supporting events.';
COMMENT ON COLUMN experience.episodes.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN experience.episodes.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN experience.episodes.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN experience.episodes.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN experience.episodes.task_id IS 'Link the experience to its originating mission';
COMMENT ON COLUMN experience.episodes.event_type IS 'Categorise the experience for retrieval';
COMMENT ON COLUMN experience.episodes.summary IS 'Provide searchable text describing what happened';
COMMENT ON COLUMN experience.episodes.room IS 'Filter memories by location';
COMMENT ON COLUMN experience.episodes.importance IS 'Rank candidates for long-term review from 0 to 1';
COMMENT ON COLUMN experience.episodes.confidence IS 'Rate how strongly the evidence supports this summary';
COMMENT ON COLUMN experience.episodes.source_refs IS 'Point to source table names and record IDs in JSON';
COMMENT ON COLUMN experience.episodes.embedding_model IS 'Identify the model and version that produced the vector';
COMMENT ON COLUMN experience.episodes.embedding IS 'Store the numeric representation for semantic similarity';
COMMENT ON COLUMN experience.episodes.consolidated_at IS 'Record successful transfer to longer-term storage';

COMMENT ON TABLE perception.sound_events IS 'Recall relevant sounds without keeping raw recordings.';
COMMENT ON COLUMN perception.sound_events.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN perception.sound_events.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN perception.sound_events.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN perception.sound_events.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN perception.sound_events.sound_type IS 'Classify the event, such as a doorbell';
COMMENT ON COLUMN perception.sound_events.bearing_rad IS 'Estimate the direction of arrival in radians when available';
COMMENT ON COLUMN perception.sound_events.frame_id IS 'Specify the reference frame for the bearing';
COMMENT ON COLUMN perception.sound_events.duration_ms IS 'Measure the event length in milliseconds';
COMMENT ON COLUMN perception.sound_events.confidence IS 'Rate confidence in the sound classification';

COMMENT ON TABLE perception.human_observations IS 'Recall recent human activity with short-lived anonymous tracks.';
COMMENT ON COLUMN perception.human_observations.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN perception.human_observations.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN perception.human_observations.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN perception.human_observations.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN perception.human_observations.session_id IS 'Limit track identity to the current boot';
COMMENT ON COLUMN perception.human_observations.person_track_id IS 'Associate observations of one person within a session';
COMMENT ON COLUMN perception.human_observations.activity IS 'Describe observed behaviour such as walking';
COMMENT ON COLUMN perception.human_observations.posture IS 'Describe body position such as seated';
COMMENT ON COLUMN perception.human_observations.distance_m IS 'Estimate separation from EPOCH in metres';
COMMENT ON COLUMN perception.human_observations.room IS 'Record where the observation occurred';
COMMENT ON COLUMN perception.human_observations.confidence IS 'Rate the reliability of the activity estimate';

COMMENT ON TABLE spatial.dynamic_obstacles IS 'Provide recent context about temporary obstructions for route analysis.';
COMMENT ON COLUMN spatial.dynamic_obstacles.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN spatial.dynamic_obstacles.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN spatial.dynamic_obstacles.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN spatial.dynamic_obstacles.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN spatial.dynamic_obstacles.track_id IS 'Associate successive observations of an obstacle';
COMMENT ON COLUMN spatial.dynamic_obstacles.object_class IS 'Describe what blocked the route';
COMMENT ON COLUMN spatial.dynamic_obstacles.map_id IS 'Identify the relevant map revision';
COMMENT ON COLUMN spatial.dynamic_obstacles.frame_id IS 'Define the position reference frame';
COMMENT ON COLUMN spatial.dynamic_obstacles.x_m IS 'Obstacle centre X in metres';
COMMENT ON COLUMN spatial.dynamic_obstacles.y_m IS 'Obstacle centre Y in metres';
COMMENT ON COLUMN spatial.dynamic_obstacles.z_m IS 'Obstacle centre Z in metres';
COMMENT ON COLUMN spatial.dynamic_obstacles.radius_m IS 'Approximate obstacle extent in metres';
COMMENT ON COLUMN spatial.dynamic_obstacles.last_seen_at IS 'Determine how recently the obstacle was confirmed';

COMMENT ON TABLE spatial.location_visits IS 'Measure room visits and reconstruct the order of exploration.';
COMMENT ON COLUMN spatial.location_visits.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN spatial.location_visits.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN spatial.location_visits.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN spatial.location_visits.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN spatial.location_visits.map_id IS 'Select the floor plan used for the visit';
COMMENT ON COLUMN spatial.location_visits.room IS 'Identify the room visited';
COMMENT ON COLUMN spatial.location_visits.entered_at IS 'Mark the start of the visit';
COMMENT ON COLUMN spatial.location_visits.exited_at IS 'Mark departure or leave empty while inside';

COMMENT ON TABLE spatial.map_changes IS 'Explain why a previously successful route might now be blocked.';
COMMENT ON COLUMN spatial.map_changes.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN spatial.map_changes.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN spatial.map_changes.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN spatial.map_changes.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN spatial.map_changes.change_type IS 'Categorise the change, such as a door closing';
COMMENT ON COLUMN spatial.map_changes.map_id IS 'Identify the affected map revision';
COMMENT ON COLUMN spatial.map_changes.frame_id IS 'Define the coordinate system of the change';
COMMENT ON COLUMN spatial.map_changes.x_m IS 'Change location X in metres';
COMMENT ON COLUMN spatial.map_changes.y_m IS 'Change location Y in metres';
COMMENT ON COLUMN spatial.map_changes.z_m IS 'Change location Z in metres';
COMMENT ON COLUMN spatial.map_changes.before_state IS 'Keep the previous state for comparison';
COMMENT ON COLUMN spatial.map_changes.after_state IS 'Record the newly confirmed state';
COMMENT ON COLUMN spatial.map_changes.confidence IS 'Rate the evidence for the change';

COMMENT ON TABLE cognition.goals IS 'Rank candidate objectives before scheduling work.';
COMMENT ON COLUMN cognition.goals.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN cognition.goals.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN cognition.goals.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN cognition.goals.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN cognition.goals.objective IS 'Describe what EPOCH could achieve';
COMMENT ON COLUMN cognition.goals.priority IS 'Rank competing objectives';
COMMENT ON COLUMN cognition.goals.status IS 'Track whether the candidate is proposed, selected or dropped';
COMMENT ON COLUMN cognition.goals.task_id IS 'Link the selected objective to its executable task';

COMMENT ON TABLE cognition.decisions IS 'Audit a planner choice against the evidence available and the actual result.';
COMMENT ON COLUMN cognition.decisions.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN cognition.decisions.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN cognition.decisions.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN cognition.decisions.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN cognition.decisions.task_id IS 'Identify the affected mission';
COMMENT ON COLUMN cognition.decisions.decision IS 'Record the chosen action or route';
COMMENT ON COLUMN cognition.decisions.reason_code IS 'Identify the rule or condition that triggered the choice';
COMMENT ON COLUMN cognition.decisions.evidence_refs IS 'Reference supporting records in JSON';
COMMENT ON COLUMN cognition.decisions.outcome IS 'Describe the observed result of the choice';

COMMENT ON TABLE cognition.hypotheses IS 'Track unverified assumptions separately from direct observations.';
COMMENT ON COLUMN cognition.hypotheses.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN cognition.hypotheses.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN cognition.hypotheses.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN cognition.hypotheses.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN cognition.hypotheses.claim IS 'State the proposition to test';
COMMENT ON COLUMN cognition.hypotheses.confidence IS 'Estimate support for the claim from 0 to 1';
COMMENT ON COLUMN cognition.hypotheses.status IS 'Distinguish unresolved, confirmed and rejected claims';
COMMENT ON COLUMN cognition.hypotheses.evidence_refs IS 'Point to observations used to evaluate the claim';
COMMENT ON COLUMN cognition.hypotheses.verified_at IS 'Record when verification was completed';

COMMENT ON TABLE system.motor_health IS 'Compare drive motors and investigate unusual resistance or heating.';
COMMENT ON COLUMN system.motor_health.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN system.motor_health.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN system.motor_health.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN system.motor_health.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN system.motor_health.device_id IS 'Identify the left or right drive motor';
COMMENT ON COLUMN system.motor_health.rpm IS 'Measure rotational speed in revolutions per minute';
COMMENT ON COLUMN system.motor_health.current_a IS 'Measure motor current in amperes';
COMMENT ON COLUMN system.motor_health.temperature_c IS 'Record motor temperature in degrees Celsius';

COMMENT ON TABLE system.servo_health IS 'Diagnose arm and gripper movement problems per joint.';
COMMENT ON COLUMN system.servo_health.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN system.servo_health.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN system.servo_health.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN system.servo_health.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN system.servo_health.device_id IS 'Identify the servo or joint';
COMMENT ON COLUMN system.servo_health.position_rad IS 'Report measured joint angle in radians';
COMMENT ON COLUMN system.servo_health.load_raw IS 'Preserve the device’s native load value without assuming torque units';
COMMENT ON COLUMN system.servo_health.temperature_c IS 'Track servo temperature in degrees Celsius';
COMMENT ON COLUMN system.servo_health.error_code IS 'Identify a device-reported fault';

COMMENT ON TABLE system.compute_health IS 'Find compute bottlenecks during perception and planning.';
COMMENT ON COLUMN system.compute_health.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN system.compute_health.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN system.compute_health.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN system.compute_health.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN system.compute_health.device_id IS 'Identify the monitored board or processor';
COMMENT ON COLUMN system.compute_health.cpu_pct IS 'Measure processor utilisation as a percentage';
COMMENT ON COLUMN system.compute_health.ram_used_mb IS 'Measure occupied RAM in megabytes';
COMMENT ON COLUMN system.compute_health.temperature_c IS 'Track device temperature in degrees Celsius';
COMMENT ON COLUMN system.compute_health.accelerator_pct IS 'Measure accelerator utilisation as a percentage if available';

COMMENT ON TABLE system.sensor_health IS 'Detect a sensor that stops publishing or delivers degraded data.';
COMMENT ON COLUMN system.sensor_health.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN system.sensor_health.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN system.sensor_health.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN system.sensor_health.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN system.sensor_health.device_id IS 'Identify the sensor or stream';
COMMENT ON COLUMN system.sensor_health.rate_hz IS 'Measure received samples per second';
COMMENT ON COLUMN system.sensor_health.dropout_pct IS 'Estimate missing samples as a percentage of expected samples';
COMMENT ON COLUMN system.sensor_health.error_count IS 'Count errors during the reporting interval';
COMMENT ON COLUMN system.sensor_health.status IS 'Summarise availability or degradation';

COMMENT ON TABLE system.energy_consumption IS 'Compare the battery energy used by different missions.';
COMMENT ON COLUMN system.energy_consumption.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN system.energy_consumption.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN system.energy_consumption.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN system.energy_consumption.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN system.energy_consumption.task_id IS 'Identify the task being measured';
COMMENT ON COLUMN system.energy_consumption.start_at IS 'Set the integration window start';
COMMENT ON COLUMN system.energy_consumption.end_at IS 'Set the integration window end';
COMMENT ON COLUMN system.energy_consumption.energy_wh IS 'Store integrated power over time in watt-hours';
COMMENT ON COLUMN system.energy_consumption.quality IS 'Flag gaps, overlapping missions or uncertain estimates';

COMMENT ON TABLE system.safety_events IS 'Review incidents after the safety controller has responded.';
COMMENT ON COLUMN system.safety_events.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN system.safety_events.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN system.safety_events.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN system.safety_events.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN system.safety_events.event_type IS 'Classify the incident, such as a watchdog stop';
COMMENT ON COLUMN system.safety_events.trigger_source IS 'Identify the sensor, operator or controller that triggered it';
COMMENT ON COLUMN system.safety_events.response IS 'Record the protective action taken';
COMMENT ON COLUMN system.safety_events.cleared_at IS 'Mark when the incident was cleared';
COMMENT ON COLUMN system.safety_events.archived_at IS 'Confirm the incident was archived before deletion';

COMMENT ON TABLE fleet.robot_status IS 'Determine which robots recently reported availability.';
COMMENT ON COLUMN fleet.robot_status.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN fleet.robot_status.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN fleet.robot_status.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN fleet.robot_status.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN fleet.robot_status.robot_id IS 'Identify the reporting robot';
COMMENT ON COLUMN fleet.robot_status.battery_pct IS 'Estimate remaining charge for task allocation';
COMMENT ON COLUMN fleet.robot_status.room IS 'Locate the robot by room';
COMMENT ON COLUMN fleet.robot_status.state IS 'Describe its operating mode or availability';

COMMENT ON TABLE fleet.shared_observations IS 'Keep a peer’s report distinguishable from EPOCH’s own observations.';
COMMENT ON COLUMN fleet.shared_observations.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN fleet.shared_observations.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN fleet.shared_observations.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN fleet.shared_observations.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN fleet.shared_observations.robot_id IS 'Identify the reporting peer';
COMMENT ON COLUMN fleet.shared_observations.observation IS 'Describe what the peer detected';
COMMENT ON COLUMN fleet.shared_observations.room IS 'Locate the reported event';
COMMENT ON COLUMN fleet.shared_observations.confidence IS 'Carry the peer’s confidence in its report';

COMMENT ON TABLE fleet.task_assignments IS 'Trace responsibility for a shared mission and connect it to local execution.';
COMMENT ON COLUMN fleet.task_assignments.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN fleet.task_assignments.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN fleet.task_assignments.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN fleet.task_assignments.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN fleet.task_assignments.robot_id IS 'Identify the assigned robot';
COMMENT ON COLUMN fleet.task_assignments.mission_id IS 'Group assignments under one fleet mission';
COMMENT ON COLUMN fleet.task_assignments.status IS 'Track acceptance and execution state';
COMMENT ON COLUMN fleet.task_assignments.assigned_at IS 'Record when the scheduler assigned the work';
COMMENT ON COLUMN fleet.task_assignments.task_id IS 'Link to the local task if EPOCH executes it';

COMMENT ON TABLE fleet.auction_bids IS 'Compare robot bids for a mission within a single auction.';
COMMENT ON COLUMN fleet.auction_bids.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN fleet.auction_bids.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN fleet.auction_bids.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN fleet.auction_bids.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN fleet.auction_bids.robot_id IS 'Identify the bidder';
COMMENT ON COLUMN fleet.auction_bids.auction_id IS 'Separate bidding rounds';
COMMENT ON COLUMN fleet.auction_bids.mission_id IS 'Identify the work being auctioned';
COMMENT ON COLUMN fleet.auction_bids.cost IS 'Store the proposed numeric cost';
COMMENT ON COLUMN fleet.auction_bids.cost_unit IS 'Identify the comparison unit, such as seconds or watt-hours';

COMMENT ON TABLE fleet.path_reservations IS 'Check which robot intends to occupy a map cell during a given interval.';
COMMENT ON COLUMN fleet.path_reservations.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN fleet.path_reservations.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN fleet.path_reservations.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN fleet.path_reservations.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN fleet.path_reservations.robot_id IS 'Identify the reservation holder';
COMMENT ON COLUMN fleet.path_reservations.map_id IS 'Select the shared map revision';
COMMENT ON COLUMN fleet.path_reservations.cell_id IS 'Identify the reserved grid cell';
COMMENT ON COLUMN fleet.path_reservations.starts_at IS 'Mark when occupancy begins';
COMMENT ON COLUMN fleet.path_reservations.ends_at IS 'Mark when the cell should become available';

COMMENT ON TABLE fleet.communication_history IS 'Diagnose delayed, lost or duplicate fleet communications without retaining payloads.';
COMMENT ON COLUMN fleet.communication_history.id IS 'Uniquely identify the row for references and retries. PostgreSQL generates a key if omitted.';
COMMENT ON COLUMN fleet.communication_history.recorded_at IS 'Order events by occurrence time. Supply the original time for delayed writes.';
COMMENT ON COLUMN fleet.communication_history.source_node IS 'Trace the record to the ROS 2 node that produced it.';
COMMENT ON COLUMN fleet.communication_history.expires_at IS 'Mark when the record becomes eligible for cleanup. Set manually for application-managed deadlines.';
COMMENT ON COLUMN fleet.communication_history.robot_id IS 'Identify the peer involved';
COMMENT ON COLUMN fleet.communication_history.message_id IS 'Correlate a fleet message with retries or acknowledgements';
COMMENT ON COLUMN fleet.communication_history.direction IS 'Distinguish inbound from outbound traffic';
COMMENT ON COLUMN fleet.communication_history.topic IS 'Identify the communication channel';
COMMENT ON COLUMN fleet.communication_history.delivery_status IS 'Record whether delivery is pending, acknowledged or failed';

COMMIT;
