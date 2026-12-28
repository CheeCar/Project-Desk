# Project Desk

Project Desk is a local dashboard for Codex on macOS. Inspired by [Claude Projects](https://support.claude.com/en/articles/9517075-what-are-projects), it brings related conversations, files, and instructions together in one workspace.

Choose a main conversation as your Coordinator. Give each part of the project its own thread, then open Overview alongside the chat to see what’s running and what needs your review.

![Trail Atlas in a simulated Codex window. The sidebar lists project threads, the Coordinator discusses a trail card, and Overview shows offline map tests running and the card ready for review.](docs/images/overview.png)

*Trail Atlas is a sample project shown in a simulated Codex window.*

## Getting started

You’ll need Codex, the Codex CLI, and Python (3.11 or later recommended). The interface is in English.

1. [Install Project Desk](INSTALL.md) with the optional entry skill. If you’re upgrading, [back up your project first](RECOVERY.md#before-switching-versions).
2. Open your project folder in Codex. In the conversation you want to use as Coordinator, ask `Enable Project Desk for this project`.
3. In Overview, select **New thread** and enter your first request.

To return later, ask `Open Overview` in the same conversation.

## Features

Select **Trail cards** in Overview to read the conversation and reply on the right. Your Coordinator chat stays open in the center.

![The Trail cards thread opens on the right with two replies about the mobile layout and a separate message box.](docs/images/thread.png)

Open task #17 to see which thread owns the review, then compare the card with the latest specification in the Library.

| Tasks | Library |
| --- | --- |
| ![Four tasks grouped by status, from the trail card review to the completed route import.](docs/images/tasks.png) | ![Project instructions, trail photos, and three versions of the trail card specification.](docs/images/library.png) |

- Pin active threads and reopen resolved conversations with their task links intact.
- Assign work, set review criteria, and record decisions.
- Link a folder on your Mac or save a copy with version history.
- Schedule runs and get notified when a task needs attention.

## Documentation

| Guide | What you can do |
| --- | --- |
| [Working in Overview](docs/guide.md) | Connect threads, review submissions, and manage files. |
| [Task transfers and cloud runs](docs/handoffs.md) | Hand off a task and verify where it ran. |
| [Language packs](docs/languages.md) | Check a translation and select it in Overview. |
| [Backups and recovery](RECOVERY.md) | Back up a board, reconnect after an upgrade, or restore a project. |
| [Privacy](PRIVACY.md) | See what stays on your Mac and what can leave it. |
| [Security](SECURITY.md) | Protect access and report a vulnerability privately. |
| [Changelog](CHANGELOG.md) | Check what was added or fixed in each release. |

## Acknowledgments

Project Desk was developed with assistance from ChatGPT (OpenAI).

## License

[MIT](LICENSE)
