# Installation

Use your regular macOS account. The installer manages the standard `~/.codex` profile. If you use a custom `CODEX_HOME` or installed the plugin manually, [check your profile](#other-profiles-and-manual-installs) first. For an existing installation, follow [Migration](#migration).

## Check your setup

- Install Codex and its CLI. The installer looks for `codex` on your path, then in the desktop app.
- Use Python 3.11 or later for built-in TOML support. Python 3.9 and 3.10 require an accessible `tomli` reader. Python must include SQLite.
- If you have a ZIP and `SHA256SUMS`, run `shasum -a 256 -c SHA256SUMS` in their folder. Stop if the result isn’t `OK`. Verify the source separately.
- Keep the extracted folder, including `.agents/plugins/marketplace.json`, outside your project and Codex profile. The local marketplace uses this path after installation.

From the folder containing `install.py`, check the package and CLI without changing your profile.

```sh
python3 -I -B install.py check
```

## Install

Close any editor that could change your Codex settings. Preview the installation without administrator privileges.

```sh
python3 -I -B install.py install --with-entry
```

Review the profile, CLI, cache, and recovery paths. The optional entry skill lets you open or enable Project Desk from any project conversation. For a new installation without it, omit `--with-entry` from both install commands. Use `check --with-entry` to check that choice in advance. An existing install keeps its entry setting. If it lacks the requested entry skill, `check` and `install` stop even when `verify` succeeds. Follow [Migration](#migration) to change the selection.

The installer runs native plugin setup in a disposable profile. It checks the disabled setting there, then adds the local marketplace and `enabled = false` to `~/.codex/config.toml`. Existing project overrides still apply. Keep private recovery copies under `~/.codex/.project-desk-setup/` confidential. They can contain credentials.

Setup and removal require macOS atomic file exchange or exclusive moves. A concurrent save can leave its actual file in the printed recovery directory and the proposed settings active. If setup stops, close other writers and follow [Interrupted setup](RECOVERY.md#interrupted-setup) before retrying.

When the preview matches your choices, apply and verify.

```sh
python3 -I -B install.py install --with-entry --apply
python3 -I -B install.py verify
```

## First use

1. Open a trusted project root in Codex. Choose the conversation that should coordinate it. For an existing board, return to its registered Coordinator.
2. Ask `Enable Project Desk for this project`. If the entry skill was just installed, you may need a new session in that folder.
3. Verify the project name and Coordinator in Overview. Keep the pairing link private. Ask `Open Overview` in the same conversation on later visits.

Without the entry skill, ask the Coordinator to run `python3 -I -B -u "$ENTRY" enable` from the project root, using the absolute path to [entry.py](entry/project-desk-entry/scripts/entry.py) for `ENTRY`. Open the returned local address. Use `open` or `disable` in place of `enable` to reopen Overview or disable the plugin for new sessions.

Enabling creates the board in `.project-desk/` and updates `.codex/config.toml` for new sessions. Keep the [private board directory](PRIVACY.md) out of version control. If the setting fails after board creation, check trust and write access, then reuse the original board.

## Migration

1. Save drafts, keep both configuration files and the previous release, and [verify an upgrade backup](RECOVERY.md#before-switching-versions). Choose a regular stop or a prepared tab handoff before stopping the service.
2. From the old release folder, run `verify` and [uninstall](#uninstall). For a prepared handoff, skip the ordinary stop.
3. Extract the update into a separate folder. Check, install, and verify it there.
4. Reopen the original project. Confirm the version, Coordinator, plugin scope, tasks, Library, and pending work. If the board differs, stop and inspect the original records.

## Uninstall

Check every project using this profile. Save drafts and verify backups and pending work. Project overrides survive removal. To turn one off, ask `Disable Project Desk for this project` while the project is active. Pause dispatch and stop idle services unless you’ve prepared an upgrade handoff.

From the original installation folder, preview removal.

```sh
python3 -I -B install.py uninstall
```

Check the paths before applying. The installer removes its settings block and moves the matching plugin and optional entry skill into private recovery storage. Projects, files, backups, and conversations stay in place. Remote work can continue.

```sh
python3 -I -B install.py uninstall --apply
```

## Other profiles and manual installs

Confirm the active profile and source before changing anything. A manual installation may enable the plugin for every project in that profile. Inspect it locally and keep the output private.

```sh
codex plugin marketplace list --json
codex plugin list --marketplace desk-local --json
```

Use the original installer or Codex plugin controls for removal. Keep a shared marketplace if another plugin uses it. The managed installer won’t take over unknown files.

## Troubleshooting

- **Check failed.** Verify the CLI, Python version, hidden marketplace file, and release folder.
- **Conflicting files.** Keep the existing profile and compare the receipt with the installed copy. Follow [Interrupted setup](RECOVERY.md#interrupted-setup) if a change stopped midway.
- **Overview won’t open.** Check the [local service and pairing](RECOVERY.md#dashboard-connection).
