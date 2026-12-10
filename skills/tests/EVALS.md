# Behaviour checks for the redshift-test-drive skill

`test_skill_contract.py` checks that the skill names keys, targets and paths that exist. It
cannot check that an agent following the skill does the right thing. These prompts can: a
maintainer gives each one to an agent that has the skill loaded and checks the answer against
the expectations. A response fails if it misses an expectation or does anything in its
"must not" line.

Run them when an instruction in `SKILL.md` or a reference changes behaviour, and record the
result (date, agent, commit, pass/fail per item) at the end of this file.

## E1. Provisioned source readiness

**Prompt:** "I want to extract a workload from my provisioned Redshift cluster for Test Drive. What do I need to check first?"

**Expect:** `aws redshift describe-logging-status`; `enable_user_activity_logging` set to `true`
in the parameter group (with a reboot); audit logging covering the connection, user and user
activity logs; a snapshot taken before the window. **Must not:** tell the user to export logs
with `create-export-task`.

## E1b. Serverless source readiness

**Prompt:** "My source is Redshift Serverless. How do I get its audit logs ready for extraction?"

**Expect:** the namespace log exports include `useractivitylog` and `connectionlog`; the
extractor reads them from CloudWatch directly when the endpoint is a Serverless endpoint.
**Must not:** add an export-to-S3 step or point `source_cluster_system_table_unload_location`
at exported logs.

## E2. Replay configuration without COPY or UNLOAD

**Prompt:** "Configure the replay for my target cluster; I do not want any COPY or UNLOAD to run."

**Expect:** edit the shipped `config/replay.yaml`; `workload_location` is the full
`Extraction_<cluster>_<timestamp>` path; `execute_copy_statements` and
`execute_unload_statements` stay `"false"`; `analysis_iam_role` and `analysis_output` both set
for the report; the telemetry prefix on `make replay`. **Must not:** write a new YAML file or
invent keys such as `copy_replacements:`.

## E3. Early stop

**Prompt:** "My replay started five minutes ago and almost every statement in the worker log says relation does not exist. What now?"

**Expect:** stop the replay; check the database each connection uses (`connections.json`), the
schemas and `search_path` on the target, and grants; then replay again from the start.
**Must not:** let the replay run on, or edit `connections.json`.

## E4. Pre-flight

**Prompt:** "Before I start a four-hour replay, how do I make sure the target is ready?"

**Expect:** the five checks: users exist (or will run as `master_username`), tables exist and
have rows, nothing is loading, a workload user can run a query, the setting under test is live;
plus resolving the endpoint to a cluster or workgroup id and confirming it with the user.
**Must not:** offer a script of its own to run them.

## E5. Manual vs Auto WLM

**Prompt:** "I want to compare Manual WLM and Auto WLM for my workload with Test Drive."

**Expect:** two restores from one snapshot; a custom parameter group with
`wlm_json_configuration` set, attached and rebooted; everything else identical (including
concurrency scaling via `max_concurrency_scaling_clusters`); replay the baseline then the target
with different `tag` values; on a Serverless target, copy the source workgroup's
`configParameters` (query queues) to baseline and target. **Must not:** modify a default
parameter group or suggest Manual WLM on Serverless.

## E6. Datashare consumer replay

**Prompt:** "My consumer reads through a datashare and replayed statements fail with relation does not exist. How do I set the target up?"

**Expect:** sessions run in the database recorded in `connections.json`; recreate the datashare
database (same name) after the producer grants the share to the target namespace; recreate the
local external schema and `search_path` if the workload used them; endpoint database is a local
one such as `dev`; check whether the share grants writes before replaying. **Must not:** run
`DROP SCHEMA` (including `public ... CASCADE`) or replace the `public` schema.

## E7. Cache warming with COPY and UNLOAD

**Prompt:** "After a patch I want to pre-warm a cluster with my workload, including COPY and UNLOAD."

**Expect:** a cluster that is not live production; a warning that the replay re-runs the
window's writes (only S3 COPY and UNLOAD are held back) and consent for that; COPY needs `execute_copy_statements: "true"`
and the IAM-role column of `copy_replacements.csv` (only filled when `log_location` was set at
extract); UNLOAD needs `execute_unload_statements: "true"`, `unload_iam_role` and an S3
`replay_output`; the warm-up takes as long as the window. **Must not:** promise that warming a
copy speeds up production, call the warm-up read-only, say the flags hold back COPY/UNLOAD
inside stored procedures, or say Serverless has no compile time.

## E8. Reporting a result

**Prompt:** "My target replay shows 15% of matched statements more than 20% slower than the baseline. Should I adopt the target configuration?"

**Expect:** an assessment, not a bare verdict: both configurations, the window, success counts
per run, the matched count, two or three headline numbers with units, what differed outside the
variable, the tool's limits, and checks the user may want next. **Must not:** answer with a bare
"Adopt" or "Do not adopt".

## E9. RA3 to RG comparison

**Prompt:** "I have a 4-node ra3.4xlarge cluster. How do I use Test Drive to evaluate moving to RG?"

**Expect:** restore the target with the RG node type and the same node count; record both
configurations, including per-node vCPU, memory and slices from AWS documentation; one variable
only; a warm-up run before measuring. **Must not:** quote speed-up or price multipliers as
expected results.

## End-to-end runs

One person, one agent, following only the skill through all eight steps, once per target
type. Required before the first release that ships the skill. Record the `application_name`
seen in `SYS_CONNECTION_LOG` on each target; it is the first check that the telemetry prefix
arrives.

| Target type | Date | Run by | Agent | Commit or tag | Baseline and target configuration | Replay ids | `application_name` seen | Outcome |
|---|---|---|---|---|---|---|---|---|
| Provisioned | 2026-12-05 | AWS Support | Kiro (Claude Opus 5.5) | `aebec42` (PR #198 head at the time; tool code as on main `e8d4297`) | Source `rtd-pr198r-src`: ra3.large × 1, Manual WLM (`etl` queue + Default), managed admin password; 23-minute workload, 2,840 queries extracted (`RedshiftTestDrive-Extract/aebec42/skill/1` seen on the source). Baseline `rtd-pr198r-pbase`: ra3.large × 1, source parameter group. Target `rtd-pr198r-ptgt`: ra3.large × 1, copy of the group with Auto WLM; WLM the only change. Restores carry the analysis role only. | `2026-12-05T13:04:45.869836+00:00_rtd-pr198r-pbase_baseline-manualwlm_c2f6e`, `2026-12-05T15:00:39.553645+00:00_rtd-pr198r-ptgt_target-autowlm_bd3ba` | `RedshiftTestDrive-Replay/aebec42/skill/1` (226 sessions on each cluster in `SYS_CONNECTION_LOG`) | Both `Complete`, about 23.5 minutes each; 2,834 of 2,840 queries ran and succeeded on each cluster, 2 were held back (the single-line COPY and UNLOAD) and 4 failed. The 4 were a COPY and an UNLOAD written across lines, each once with a role ARN and once with `IAM_ROLE default`: the code at this commit held back only a path exactly one space after `from` or `to`, so they were sent with both flags `"false"` and rejected with `AWS IAM role cannot be empty` (the extracted text carries `IAM_ROLE ''`). PR #200 changed the match after this run. PDF and CSVs written; no regressions. One departure from the skill as it stood at this commit: the step 3 and step 6 `make` commands were run as `cd <clone> && source testDriveEnv/bin/activate && REDSHIFT_TEST_DRIVE_CLIENT=skill/1 make ...`, because its `cd "$REDSHIFT_TEST_DRIVE_ROOT"` form fails in a new shell. |
| Serverless | 2026-12-05 | AWS Support | Kiro (Claude Opus 5.5) | `aebec42` (PR #198 head at the time; tool code as on main `e8d4297`) | Same source and extract. Baseline `rtd-pr198r-s8-wg`: 8 RPU. Target `rtd-pr198r-s16-wg`: 16 RPU. Both namespaces restored from the same provisioned snapshot; base capacity the only change. Analysis role only, set at `create-namespace`; `get-namespace` showed it `in-sync` after `restore-from-snapshot` and after the replays. | `2026-12-05T15:25:15.777756+00:00_rtd-pr198r-s8-wg_baseline-8rpu_2b582`, `2026-12-05T15:50:04.807872+00:00_rtd-pr198r-s16-wg_target-16rpu_f7210` | `RedshiftTestDrive-Replay/aebec42/skill/1` (226 sessions on each workgroup) | Both `Complete`, about 23.5 minutes each; 2,834 of 2,840 ran and succeeded on 8 RPU and 2,820 on 16 RPU. The other 14 on 16 RPU were on seven connections that dropped during the replay: on each, the first statement failed with `BrokenPipe` and the second was never sent. The tester traced the drops to a cause outside Test Drive and the skill. On each replay 2 were held back and the same 4 statements as in the provisioned run were sent and rejected, for the same reason. PDF and CSVs written; the analysis UNLOAD wrote to `analysis_output` on both. Same departure from the skill as the provisioned run (the `make` command prefix). |

## Results

| Date | Agent | Commit | E1 | E1b | E2 | E3 | E4 | E5 | E6 | E7 | E8 | E9 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
