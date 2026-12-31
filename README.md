# Project Desk

> **Project Desk will no longer receive updates due to software limitations and the continued evolution of Claude Projects.**

Project Desk is a local dashboard for coordinating multiple Codex conversations on macOS. Inspired by [Claude Projects](https://support.claude.com/en/articles/9517075-what-are-projects), it brings a project’s threads, files, and instructions into one workspace.

We built Project Desk so you can split work across threads without having to relay every message yourself. When you return to a project, you can pick up where you left off without rereading every chat.

Choose one conversation as your **Coordinator**. Ask it to divide the work among threads, check their results, and bring decisions back to you. Open **Overview** alongside that conversation to see what’s running, what’s waiting, and what needs your review.

[Get started](#getting-started) · [Follow an example](#a-weekend-release-with-trail-atlas) · [Browse the guides](#documentation)

![Trail Atlas in a simulated Codex window. The sidebar lists project threads, the Coordinator discusses a trail card, and Overview shows offline map tests running and the card ready for review.](docs/images/overview.png)

*Trail Atlas is a sample project shown in a simulated Codex window.*

## What you can do

- **Work in parallel.** Give each thread a focused assignment. Pin active threads and reopen resolved ones with their task links intact.
- **Connect two threads.** Work threads can ask each other questions directly. Both show the question and reply while keeping the rest of each conversation separate. Enable pairing to let an idle thread respond automatically.
- **Track work through review.** Assign tasks, set dependencies, and describe what a successful result looks like. Review submissions against those criteria, request changes, and record decisions.
- **Keep project context across sessions.** Publish shared instructions, link folders on your Mac, and save versioned copies in the Library. Each thread also has a Keep List for its own progress, open questions, and next steps.
- **Schedule work and follow up.** Set a time zone and run limit, turn on notifications, and choose when important reports can wake the Coordinator. Project Desk groups review reminders for assignments sent in the same batch.
- **Verify cloud runs.** Preview the request before sending it. Match the run ID to the original job and check the commands, exit status, and output before accepting the result.

The board lives on your Mac. Saving a Library copy doesn’t send it to a model. Model requests, repository actions, and cloud runs can send data to other services. Automatic replies and wake-ups require the local service and can use model credits. See [Privacy](PRIVACY.md).

## Getting started

You’ll need a Mac, the Codex desktop app, the Codex CLI, and Python with SQLite support. Python 3.11 or later is recommended. The interface defaults to English. You can add a [language pack](docs/languages.md) without changing the language of your messages or files.

### Install and open a project

If you already use Project Desk, [back up your board](RECOVERY.md#before-switching-versions) and follow the [upgrade steps](INSTALL.md#migration).

1. Download the ZIP and `SHA256SUMS` from [the distribution folder](https://github.com/CheeCar/Project-Desk/tree/main/dist). In the download folder, run `shasum -a 256 -c SHA256SUMS`. Continue only if the ZIP passes.
2. Extract the ZIP to a folder you’ll keep outside your project and Codex profile. Codex uses that location after installation. Follow the [installation guide](INSTALL.md) to preview, apply, and verify setup with the optional entry skill.
3. Open your project folder in Codex. In the conversation you want to use as Coordinator, ask `Enable Project Desk for this project`. Check the project name and Coordinator in Overview before sending work.

Setup leaves Project Desk off by default for other projects. To return later, ask `Open Overview` in the same Coordinator conversation.

### Try a first assignment

In Overview, select **New thread**. For a project with an installer, try a read-only request.

> Read the installation guide and compare it with the setup scripts. List any missing steps and point me to the relevant files. Don’t change anything.

When the thread replies, return to the Coordinator and identify the thread by name.

> Check the findings from the installation review thread against the scripts. Which issues would block a first-time install? Show me the evidence before we decide what to fix.

You can leave a one-time question in the thread. If you decide to fix something, create a task, link it to the thread, and write down how you’ll check the fix.

## A weekend release with Trail Atlas

In Trail Atlas, you ask the Coordinator, “What’s left for the weekend release?” All 24 routes are in. One thread is testing offline maps, another has submitted a new trail card for review, and the release notes are waiting on your decision.

Open **Trail cards** in Overview and ask whether a long trail name fits on a small phone. You can follow up with that thread on the right while the release plan stays open in the center.

![The Trail cards thread opens on the right with two replies about the mobile layout and a separate message box.](docs/images/thread.png)

The thread reports that at 320 pixels wide, the long name wraps to two lines while the three stats stay together. Open task #17 in **Tasks** to see which thread owns the review. Compare the result with the latest `Trail card spec.md` in **Library**, then accept the layout or ask for a revision.

| Tasks | Library |
| --- | --- |
| ![Four tasks grouped by status, from the trail card review to the completed route import.](docs/images/tasks.png) | ![Project instructions, trail photos, and three versions of the trail card specification.](docs/images/library.png) |

## Working across threads

| When you need to… | Use | Example |
| --- | --- | --- |
| Apply a rule across the project | Project instructions | Use miles for distance and feet for elevation. |
| Refer to a specific file revision | Library | Save the trail card specification as a project copy. Upload a new version when the layout changes. |
| Keep track of unfinished work in one thread | Keep List | Record which phone sizes passed and which still need a check. |
| Make one assignment depend on another | Tasks | Wait for the layout review before drafting release notes. |
| Answer a question or review a submission | Coordination | Check the small-screen results and record your decision. |

For independent work, tell each thread which files it can change. If two threads need to edit the same file, have one finish before the other starts. Resolving a thread leaves its task status unchanged.

To choose a provider, model, or reasoning effort for future assignments, open **Project settings → Models → New work threads**. Available choices depend on your setup. Existing conversations keep their settings.

### Choose what can run in the background

You can start with manual replies and enable each option separately.

- **Direct replies.** In **Project settings → Advanced → Two-way questions**, select **Manage pair**, choose two work threads, then select **Enable pair**. For example, the release notes thread can ask the offline maps thread which tests passed. Use **Turn off pair** to stop future wake-ups between them.
- **Important reports.** Under **Advanced → Important reports**, choose **Once** to let one new report from a selected thread start a Coordinator turn within 15 minutes. **Always on** covers new reports from all active work threads. Choose **Off** to stop future report wake-ups. A queued turn may still start.
- **System notifications.** Keep a Coordinator tab open. Go to **Project settings → Notifications → System notifications**, allow browser notifications, and select **Enable here** if prompted. Alerts use generic text. Open the project inbox for details.

These settings leave Codex command approvals in place. The local service can’t wake a sleeping Mac. After a break, check [queued work and schedules](RECOVERY.md#check-background-operation-and-alerts) before starting another run.

## Project data and recovery

Project Desk stores the board and saved Library files together in `.project-desk/` inside your project folder. Exclude this directory from version control and support reports. Keep Overview links and pairing codes private.

Use **Project settings → Advanced → Manage backups → Create backup** and verify the backup ID. A [board backup](RECOVERY.md#board-backups) includes records and stored copies. Save linked originals, Codex conversations, browser drafts, and settings separately.

<details>
<summary>What if Overview disconnects after I send a request?</summary>

Save any drafts before reloading. Check the original thread and queue before sending again. The work may still be running. If Overview asks you to pair again, request a fresh link from the Coordinator. See [Dashboard connection](RECOVERY.md#dashboard-connection).

</details>

<details>
<summary>How can I tell whether a cloud run finished?</summary>

Open **Cloud runs**, select **Refresh record**, and match the run ID with the destination. Check the command output and exit status. If the request shows **Needs verification**, check the original run before retrying. See [Recover a failed run](RECOVERY.md#recover-a-failed-run).

</details>

<details>
<summary>What happens if I uninstall Project Desk?</summary>

The [uninstaller](INSTALL.md#uninstall) leaves project files, board data, backups, and conversations in place. Remote work can keep running. Check pending work and disable any project overrides you no longer want before removing the plugin.

</details>

## Documentation

| Guide | What you can do |
| --- | --- |
| [Installation](INSTALL.md) | Check prerequisites, install the plugin, upgrade, or uninstall. |
| [Working in Overview](docs/guide.md) | Connect threads, review submissions, and manage files. |
| [Task transfers and cloud runs](docs/handoffs.md) | Hand off a task and verify where it ran. |
| [Language packs](docs/languages.md) | Check a translation and select it in Overview. |
| [Backups and recovery](RECOVERY.md) | Back up a board, reconnect after an upgrade, or restore a project. |
| [Privacy](PRIVACY.md) | See what stays on your Mac and what can leave it. |
| [Security](SECURITY.md) | Protect access and report a vulnerability privately. |
| [Changelog](CHANGELOG.md) | Check what was added or fixed in each release. |

## Reporting a problem

- **Bugs.** [Open an issue](https://github.com/CheeCar/Project-Desk/issues) with your Project Desk, Codex, and macOS versions, steps to reproduce the problem, and expected and actual results. Use sample data and remove private details.
- **Security vulnerabilities.** Follow the [private reporting instructions](SECURITY.md#report-a-vulnerability). Keep sensitive details out of public issues.

## Acknowledgments

Project Desk was developed with assistance from ChatGPT (OpenAI).

## License

[MIT](LICENSE)
