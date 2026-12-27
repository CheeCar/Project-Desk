# Privacy

The board lives on your Mac. Model requests, repository actions, and cloud runs can send data to other services. Review the destination, permissions, and attachments before you send or schedule work.

## Local data

| Location | Contents |
| --- | --- |
| `.project-desk/desk.sqlite3` | Tasks, conversation links, instructions, memory, thread notes, decisions, schedules, and activity |
| `.project-desk/storage/` | Library copies, versions, and retained files |
| `.project-desk/backups/` | Recovery copies, including older data |
| Browser profile | Display preferences and notification state |

Exclude `.project-desk/` from version control, shared folders, and support reports. Linked originals and Codex conversation history are stored separately. [Back up the board](RECOVERY.md#board-backups) and keep those originals.

## Sharing and background work

- A model request can include messages, files, instructions, and project context. Authorized schedules and wake-ups can start turns while you’re away.
- Connection checks can contact the selected service. Inspect task titles, criteria, and status before sharing a manual export.
- System notifications use generic text. The approval hook sends local activity identifiers to the board. Only the host can grant command approvals.

Pausing dispatch leaves accepted work running. Check the original conversation or service for its status. Uninstalling leaves project data, backups, and provider history intact.
