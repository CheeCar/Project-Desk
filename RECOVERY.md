# Recovery

Save drafts and selected files first. Check the original conversation, queue, and receipts before retrying an action. A disconnected tab can hide work that’s still running.

## Dashboard connection

From the original project root, ask the registered Coordinator to check the installed service. Set `PANEL` to the absolute path of its `skills/coordinator/scripts/panel.py`.

```sh
python3 -B "$PANEL" --status
```

Wait if the supervisor is retrying. Investigate an unfamiliar process or port conflict before continuing. Leave locks in place. To reuse the verified service or restart an idle one, run `python3 -B "$PANEL" --guard`.

### Resume in the same tab

During a [prepared upgrade](#before-switching-versions), leave one paired Coordinator tab open, even if a connection error appears. Check the restored role, thread, and text before continuing. Attachments cannot survive a reload.

After a normal stop, expired handoff, or failed identity check, select **Pair again** and get a fresh private Overview link from the Coordinator. A nine-digit code provides basic access only. If redemption is uncertain, request a new link.

### Check background operation and alerts

In **Project settings → Advanced → Local service**, inspect scheduler checks, wake permissions, and queued work. A foreground service ends with its terminal. The guard can restart a failed child but can’t wake a sleeping Mac. Temporary grants expire on restart. Verify pending work in the original thread.

For system alerts, keep a Coordinator tab open. In **Project settings → Notifications → System notifications**, allow the browser request and choose **Enable here** if needed. Check macOS permissions, browser storage, and Web Locks. Only new activity triggers alerts. Check the inbox for missed items.

## Before switching versions

Keep the old installer, runtime, and personal and project settings. Save drafts separately. From the original root, set `DESK` to the installed Coordinator’s absolute `scripts/desk.py` path.

```sh
python3 -B "$DESK" show
python3 -B "$DESK" upgrade-preview
python3 -B "$DESK" backup list
```

Verify the project, Coordinator, and board format. Stop on an unknown format. For a `current` board, create an upgrade backup and confirm the new ID is valid.

```sh
python3 -B "$DESK" backup create --upgrade
python3 -B "$DESK" backup list
```

Resolve uploads, writes, approvals, queues, and transfers. Choose how to stop the idle service **before** [installing the update](INSTALL.md#migration).

- **Regular stop.** Run `python3 -B "$PANEL" --stop` with the original script. Confirm shutdown and plan to pair again.
- **Keep the tab paired.** For a compatible, active project, leave the guard running and one Coordinator tab open. Set `TARGET_PANEL` to the verified new release’s `scripts/panel.py`. Run `python3 -B "$TARGET_PANEL" --stop-for-upgrade`. Confirm `state` is `stopped` and `upgrade` is `true`. An ordinary stop ends the handoff.

After installation, verify the project, version, file and task counts, and plugin scope. For a prepared handoff, point `PANEL` at the newly installed script and run `python3 -B "$PANEL" --guard` within ten minutes. Wait for the original tab to reconnect. Only the first eligible tab recovers automatically.

To cancel before starting the new service, run `python3 -B "$TARGET_PANEL" --stop` and confirm `upgradeCancelled`.

### Older boards

Only the registered Coordinator can convert an active legacy board when opening Overview. Stop other writers and keep the original workspace. Conversion saves a private recovery copy and checks it before committing. Unverified links can be cleared. Check linked folders and reselect external originals if needed.

If interrupted, keep the database, storage, journal, `conversion.pending`, and recovery copy together. Check free space and reopen as the same Coordinator. If verification fails, stop. Inspect `upgrade-preview` offline and preserve the journal. Never initialize a second board or let an older writer open an upgraded one. A rollback needs the matching old runtime and pre-upgrade state. Save later changes separately.

## Board backups

Use **Project settings → Advanced → Manage backups → Create backup**. Verify its ID and repeat after a Coordinator transfer. Backups include board records and stored material. Save linked originals, native conversations, browser drafts, and settings separately.

### Library content and upgrades

Keep all of `.project-desk/` together. The database indexes files in `storage/`. Neither part can reconstruct the other. Deleting a project removes its active index and embedded data even when files remain on disk.

**Library → Library storage → Check storage** reports missing, damaged, retained, and unindexed files without changing them. Preserve unindexed copies after an interruption. A restore needs space for both restored data and a safety copy. Missing bytes can block that copy.

### Restore a working board

1. Save drafts, resolve open operations, and pause dispatch. Return an archived project to the paused state.
2. Preview the backup. Check its full ID, project, Coordinator, and proposed replacements. An intact backup can still belong to a different project.
3. Obtain approval for that exact replacement. Confirm with the full project name and current single-use proof. Keep the safety copy. If the result is unclear, inspect the board before retrying.
4. Leave the project paused. Verify files, tasks, links, instructions, permissions, and schedules. Retained members keep current Keep Lists. Removed members lose access. Review existing remote runs separately.

### Offline recovery

Stop all writers and preserve the original state directory. For a healthy paused board, use `backup preview ID`. Reserve `backup rescue-preview ID` for database damage, a missing database, or confirmed file loss. With a working database, pause and resolve blockers first.

Rescue can discard newer records, detach workers, and lose access to Keep Lists and grants. Obtain separate approval for that loss. With a successful preview, use the matching `backup restore ID --proof PROOF --confirm NAME` or `backup rescue ID --proof PROOF --confirm NAME`. Keep proofs private and verify the board before resuming.

## Interrupted setup

Stop profile changes. Preserve `~/.codex/.project-desk-setup/` and the current profile separately. Backups may contain credentials.

1. Compare the account, `CODEX_HOME`, release path, and `pending.json` with the named recovery directory. A matching `finished.json` records completion.
2. Compare the live settings with `config.before` (if a file existed) and `config.proposed` (if writing a file). Check `exchange` too. Before an atomic swap it holds the proposal. Afterward it holds the actual displaced file, which can contain a newer save. Removal of the last block can move the whole file to `removed`. An exclusive create leaves a competing new file in place.
3. Keep every version. The proposal may be active even after a conflict. Reconcile unrelated edits in a separate private copy. Verify the managed block, cache, entry skill, and receipt against the same release. For removal compare active and retired copies. Never blindly restore the preimage over later saves.
4. With the profile owner's confirmation, finish or reverse only the verified steps. Keep the personal plugin default off and retain project overrides. Move `pending.json` into the private recovery folder only after the profile and receipt agree. Keep unknown files and stop if anything is unclear. Run [`check`](INSTALL.md#check-your-setup) for a clean profile or [`verify`](INSTALL.md#install) for an intact installation.

## Recover a failed run

Check the original thread, commands, exit status, and queue. **Mark reviewed** clears the incident without resending input.

For [cloud runs](docs/handoffs.md#run-a-task-in-the-cloud), select **Refresh record** and match the run ID at the host. If eligible, choose **Review remaining work** and preview only unfinished steps. Verify the environment, scope, and potential cost before confirming. If the original environment was removed, provide its replacement explicitly.
