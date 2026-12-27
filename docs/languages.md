# Language packs

## Manage local languages

English is the default and fallback. An optional pack changes the interface in this browser. Messages, file names, instructions, and history keep their original text.

From the project root, set `packs` to the absolute path of [language_packs.py](../plugins/project-desk/skills/coordinator/scripts/language_packs.py) from the installed release. Check the pack before registering it.

```sh
python3 -B "$packs" check sample.json --json
python3 -B "$packs" layout sample.json
```

Review translations of permissions, costs, and destructive actions. Use trusted files only. The local service exposes registered labels to the interface. Keep private information out of them.

```sh
python3 -B "$packs" register sample.json
python3 -B "$packs" list
```

Save drafts, finish pending actions, restart the local service, and reopen Overview. Choose **Project settings → General → Display language**. The selector appears only when an optional pack is available.

Use `register sample.json --replace` to update a reviewed pack or `remove en-XA` to unregister that locale. Replacing or removing a selected pack resets the preference. Keep `.project-desk/languages/registry.json` private.

## Create a pack

Choose an unused output path. Redirection overwrites an existing file.

```sh
python3 -B "$packs" template en-XA --name "Sample" > sample.json
```

- Keep the template metadata, `locale.name`, and baseline fingerprints. Use `--dir rtl` for right-to-left text.
- Translate the [interface](../plugins/project-desk/skills/coordinator/locales/en.json) and [service](../plugins/project-desk/skills/coordinator/locales/service.en.json) dictionaries. Preserve placeholder names and counts. Use plain text without markup, scripts, or external references.
- Use one UTF-8 JSON file up to 4 MiB. The registry holds 24 MiB. Use direct paths without symlinks.
- Run `check sample.json --strict --json` against each update. Review changed entries before moving translations into a fresh template. Missing or stale entries use the fallback.
- Check layout with a local Chromium browser. Exit 1 flags incomplete strict coverage or overflow. Exit 2 means invalid input or an unavailable check. Review the wording and live screens separately.
