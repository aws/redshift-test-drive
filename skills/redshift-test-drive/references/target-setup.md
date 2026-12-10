# Target setup

## Contents

- [The equal-compute rule](#the-equal-compute-rule)
- [Restore the baseline and the target](#restore-the-baseline-and-the-target)
- [Apply the change under test](#apply-the-change-under-test)
- [Hold everything else constant](#hold-everything-else-constant)
- [Warm-up run](#warm-up-run)
- [Alerts to give before running](#alerts-to-give-before-running)
- [Three or more candidates](#three-or-more-candidates)

## The equal-compute rule

Change one thing. Baseline and target are restored from the same snapshot, replay the same
`Extraction_*` folder, and differ only in the configuration under test.

- Record both configurations before the first replay:
  `aws redshift describe-clusters --cluster-identifier <id> --query 'Clusters[0].{NodeType:NodeType,Nodes:NumberOfNodes}'`
  or `aws redshift-serverless get-workgroup --workgroup-name <wg> --query 'workgroup.baseCapacity'`.
  These go next to every number you report.
- Changing node type: keep the node count unless the count is the variable. Different node
  types have different vCPU, memory and slice counts per node; look them up in the AWS
  documentation and report them, because a gain can come from extra capacity rather than the
  node type itself.
- A target with less compute than the baseline is expected to regress. Say so before running.
- Moving off DC2: DC2 keeps data on local SSD, RA3 and RG use managed storage, so a restored
  target starts with a cold result cache and local compile cache (AWS: a restore from the latest
  DC2 snapshot pre-loads the hottest blocks). Match total memory rather than node count, and plan
  a warm-up run.

## Restore the baseline and the target

From a snapshot taken before the extracted window (`core/README.md`, Replay, "Preparation"):

```bash
aws redshift restore-from-cluster-snapshot --cluster-identifier <baseline-id> \
    --snapshot-identifier <snapshot> --region <region> \
    --cluster-parameter-group-name <source-parameter-group> --cluster-subnet-group-name <subnet-group> \
    --vpc-security-group-ids <sg-id> --iam-roles <analysis-role-arn>
aws redshift restore-from-cluster-snapshot --cluster-identifier <target-id> \
    --snapshot-identifier <snapshot> --node-type <node-type> --number-of-nodes <n> --region <region> \
    --cluster-parameter-group-name <target-parameter-group> --cluster-subnet-group-name <subnet-group> \
    --vpc-security-group-ids <sg-id> --iam-roles <analysis-role-arn>
aws redshift create-tags --resource-name <cluster-arn> --tags Key=test-drive-run,Value=<id>
```

A Serverless target is restored into its own namespace and workgroup. Create both first:
`restore-from-snapshot` restores into an existing namespace and takes no roles, capacity or queue
settings of its own, so set them when creating the namespace and the workgroup:

```bash
aws redshift-serverless get-workgroup --workgroup-name <source-wg> --query 'workgroup.configParameters'
aws redshift-serverless create-namespace --namespace-name <ns> --region <region> \
    --iam-roles <analysis-role-arn> --tags key=test-drive-run,value=<id>
aws redshift-serverless create-workgroup --workgroup-name <wg> --namespace-name <ns> --region <region> \
    --base-capacity <rpu> --config-parameters '<configParameters-from-the-first-command>' \
    --subnet-ids <subnet-ids> --security-group-ids <sg-id> --tags key=test-drive-run,value=<id>
aws redshift-serverless restore-from-snapshot --namespace-name <ns> --workgroup-name <wg> \
    --snapshot-arn <provisioned-snapshot-arn> --region <region>
```

Restores must be reachable from the host. Tag them with the run (for example `test-drive-run=<id>`)
so [cleanup](cleanup.md) can verify what it deletes.

Without `--cluster-parameter-group-name` a restore gets the default parameter group, whose WLM is
Auto, and without `--iam-roles` it has no roles, so the analysis UNLOAD fails. Attach the source's
group to the baseline and never modify it. Give the target a copy that differs only in the setting
under test: create a group, then set the values from
`aws redshift describe-cluster-parameters --parameter-group-name <source-parameter-group> --source user`.
Pass `--iam-roles` only `analysis_iam_role` (it must be able to write to `analysis_output`). Add
other roles only when the workload needs them: Spectrum, federated queries, Lambda UDFs, the
replacement roles of a consented COPY or UNLOAD replay, and COPY or UNLOAD inside stored
procedures (a `CALL` is never held back). With the flags `"false"`, a top-level COPY or UNLOAD is
held back; one the match misses carries the `IAM_ROLE ''` the audit log recorded and fails
whatever roles the restore has. Add `--manage-master-password` when the source keeps its admin
password in Secrets Manager; the restore is rejected without it. `restore-from-cluster-snapshot`
has no `--tags`, so tag each restore with `aws redshift create-tags` right after.

The Serverless restore has no `--iam-roles`: the roles come from `create-namespace`, again only
`analysis_iam_role` unless the workload needs the source's roles. Give both workgroups the same
`--config-parameters`, copied from the source workgroup with the `get-workgroup` line above (a
provisioned source has no workgroup, so give both the same parameters). Add
`--manage-admin-password` to the restore when the source keeps its admin password in Secrets
Manager; without it the restore reuses the admin credentials the source had when the snapshot was
taken. The namespace and workgroup take `--tags` directly.

## Apply the change under test

| Change | How |
|---|---|
| Manual vs Auto WLM | Edit the target's copy of the source parameter group (above): set the WLM JSON you test, attach it with `aws redshift modify-cluster --cluster-parameter-group-name`, reboot, and check `ParameterApplyStatus` is `in-sync`. Never modify a default parameter group or the source's own group. |
| Multi-queue manual to Auto | Suggest an intermediate run with a single manual queue: it separates queue consolidation from the Auto WLM algorithm |
| Node type or count | `restore-from-cluster-snapshot` with `--node-type`/`--number-of-nodes` (above), or `aws redshift resize-cluster` on an existing restore |
| Provisioned to Serverless | Restore the provisioned snapshot into a namespace and workgroup (above) |
| Serverless base capacity | `aws redshift-serverless update-workgroup --workgroup-name <wg> --base-capacity <rpu>`; wait for the workgroup to be `AVAILABLE` |
| New patch | `aws redshift modify-cluster --maintenance-track-name <track>` on the target; see [patch-validation-and-cache-warming](patch-validation-and-cache-warming.md) |
| Datashare consumer size | See [datashare-consumer](datashare-consumer.md) |
| Existing non-production endpoint | Allowed if the user confirms it is not production and may change; record its configuration as above |

Manual WLM exists only on provisioned clusters. Serverless has query queues with monitoring rules
(`wlm_json_configuration` in the workgroup's config parameters) or workgroup-wide limits such as
`max_query_execution_time` instead. A new workgroup starts with defaults, so copy the source
workgroup's `configParameters` to both baseline and target. Enabling queues cannot be undone, so add
them only to workgroups created for the test. A Serverless target's main variable is base capacity.

## Hold everything else constant

- **Concurrency scaling:** it is enabled per queue in the WLM JSON (`concurrency_scaling`);
  make each queue's setting identical on both. `max_concurrency_scaling_clusters` only caps it:
  set it to the same value in both parameter groups. It is a parameter-group parameter, not a
  `modify-cluster` option.
- **Result cache:** decide whether the comparison runs with it on or off and make it identical
  on both. To turn it off for the replayed users:
  `ALTER USER <user> SET enable_result_cache_for_session TO off;` on both restores.
- **Parameter group:** identical apart from the variable under test.
- **Maintenance track:** identical unless the patch is the variable.

## Warm-up run

A restore starts with a cold result cache and local compile cache. When node types differ,
after a DC2 move, or before validating a patch, replay once on each restore with `tag` set to
`warmup-<name>` and without `analysis_output`, then run the measured replays with the real tags. Warm both, not only the
target: a replay also re-runs the workload's writes, so warming one side alone leaves the two
restores with different data. Skip the warm-up when comparing two WLM settings on restores that
have already run the workload equally, or when cold-start behaviour is the thing being measured.
Tell the user a warm-up doubles the replay time on each restore.

## Alerts to give before running

Present these together, after the configurations are known and before the first replay.
They are warnings, not blocks.

- The window is under 30 minutes: it may miss the workload's variety; suggest 1–4 hours around the peak.
- The extract is more than 30 days old: tables, data volumes and queries may have changed; suggest re-extracting.
- Node count or total memory differs between baseline and target by more than about 20%:
  results will mix the configuration change with a capacity change.
- Only one Serverless base capacity is being tested: suggest two or three values.

## Three or more candidates

For three or more configurations (node types, RPU sizes, WLM variants, datashare consumer
sizes), propose NodeConfigCompare (`tools/NodeConfigCompare/README.md`). It creates the
clusters and workgroups, runs the replays and builds the comparison views. It pauses
provisioned clusters afterwards when `AUTO_PAUSE` is true; the user deletes the clusters,
workgroups and namespaces.
