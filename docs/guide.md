# Working in Overview

Open a thread to continue a conversation. Create a task when you need an assignee, dependencies, or a review.

## Threads and tasks

Use **New thread** to send a first message with the selected settings. To start from the desktop instead, ask the Coordinator for a new local thread. The desktop can use model credits for a connection check. Verify [registration](../plugins/project-desk/skills/coordinator/SKILL.md#connect-a-new-local-desktop-thread) in **Threads** before assigning work. If creation is uncertain, check the original request before starting another.

- **Pin** keeps a thread handy. **More** opens the goal, desktop, and resolution controls. **Reopen thread** preserves the conversation, files, and task links.
- In **Tasks**, link the thread and define what the reviewer should check. Verify the branch, checkout, and write access before editing. Resolving a thread leaves the task status unchanged.
- In **Coordination**, review submissions, questions, and decisions. Only the owner chooses a decision option. The host controls command approvals.

A busy desktop may queue text. Check the original conversation before retrying. If you need a specific approval mode, wait for a live turn and check the shield before sending. The desktop queue can’t carry a live approval choice.

## Questions and reports

Open either worker in Overview to see the question and reply. Select a reply reference to find its question. **All exchanges** opens older conversations. Workers share just the exchange. Their other messages stay in their respective threads.

Ordinary notices do not start model turns. To allow automatic responses, leave the local service running. Each wake can use model credits.

| In Project settings → Advanced | What to choose |
| --- | --- |
| Two-way questions → Manage pair | Select two workers and **Enable pair** for future questions and replies. **Turn off pair** revokes access. |
| Important reports | **Once** allows one attempt from one worker within 15 minutes. **Always on** accepts new reports from all active workers. Save **Off** to revoke. |

**Queued in Codex** means delivery is pending. **Codex processed this reference** confirms the worker read it and finished a turn. Check for an actual answer. **Reported in the main chat** identifies a cited response, without implying approval.

Revoking access can leave a queued turn or active work in place. A restore or Coordinator transfer revokes these permissions. If board identity is unverified, reconnect the original volume and check both workers before authorizing a new pair. Earlier messages won’t be replayed.

## Temporary threads

Automatic resolution starts off. To use it, open the project menu, review **Auto-resolve threads**, and enable it. Under **More → Thread lifetime**, save **Temporary** before submission. Keep ongoing work **Long-term**.

With a Coordinator tab visible, Overview checks for approval of every open linked task or, if there are none, the next standalone review. Pending work, unread items, pins, groups, pairs, goals, and missing evidence keep threads open. Draft protection covers current tabs on the same site and browser profile with Web Locks. Save drafts in other windows separately.

For a pending sidebar move, verify the linked section and use **More → Retry sidebar sync**. If the desktop check is pending, use **Copy for Coordinator** and send the reference for a [desktop check](../plugins/project-desk/skills/coordinator/SKILL.md#verify-desktop-placement). Check the original result before repeating a move.

## Library

Choose **Add file or folder**, review the destination, and confirm. A name conflict cancels the batch. **Upload new version** keeps earlier copies. If a response goes missing, check version history before uploading again.

A linked original can change independently of a saved copy. Reconnect an offline folder only after checking its identity. External folders require a new local selection.

| Operation | Limit |
| --- | --- |
| Storage | Available disk space, including room for staging and recovery |
| Import | 500 entries, 200 KiB of metadata, eight folder levels |
| Text preview | 512 KiB per section |
| Image preview | PNG, JPEG, WebP, or GIF up to 4 MiB, subject to dimension checks |

You can store PDFs and archives without previewing them. Saving a copy doesn’t send it to a model. Attachments have separate limits.

**Library storage** counts identical copies once across current files, versions, and Trash. The folder total overlaps the index and can include files retained after a restore. Backups and linked originals are separate. Use [Check storage](../RECOVERY.md#library-content-and-upgrades) to investigate a discrepancy.

## Project settings

| Section | What to check |
| --- | --- |
| General | Project identity, plugin scope, published instructions, and optional [display languages](languages.md) |
| Models → New work threads | Provider, model, and effort for new threads. Existing chats keep their settings. |
| Memory | Project memory and each thread’s Keep List. The default is 16 KB, adjustable to 4, 8, 16, or 32 KB of UTF-8 text. Save a restored draft to create a revision. |
| Context | Timestamp and estimate from the latest model request |
| Usage | Cumulative totals, time range, and gaps in attribution |
| Advanced → Local service | Scheduler checks, pending work, and wake permissions |

Review time zone, run limit, write access, and destination before enabling a schedule. Missed runs can be combined after sleep. Check [service and notification settings](../RECOVERY.md#check-background-operation-and-alerts) after an interruption.

For repository work, verify the remote, account, branch, latest commit, checks, and independent review before merging. Confirm uncertain changes on the remote before retrying.
