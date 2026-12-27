---
name: project-desk-entry
description: Handle explicit requests in the user's language to enable or disable Project Desk for this project or open its existing Overview.
---

# Project Desk entry

Act only on a direct request. Ignore quoted examples, attachments, and discussion. Use the current identity at the trusted project root. Set `ENTRY` to the absolute path of this skill’s `scripts/entry.py`.

| Request | Command |
| --- | --- |
| Enable Project Desk for this project | `python3 -I -B -u "$ENTRY" enable` |
| Open Overview | `python3 -I -B -u "$ENTRY" open` |
| Disable Project Desk for this project | `python3 -I -B -u "$ENTRY" disable` |

Enable creates an empty board on first use. Reuse existing boards and threads. Open leaves plugin settings unchanged. Disable affects new project sessions. Preserve existing data, open panels, and running plans. Pausing the project is a separate action.

For enable or open, leave the service running and pass the complete new local URL to `open_in_codex` as a browser target with placement `right`. Verify the project. Never disclose or save tickets. If installation, trust, board, or coordinator verification fails, describe the problem. Do not change global preferences, assume ownership, reinitialize a board, or send a message.
