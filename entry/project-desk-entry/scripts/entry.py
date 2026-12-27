"""Load only the installed Project Desk plugin, including when it is disabled."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


def installed():
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve(strict=True)
    binary = shutil.which("codex") or "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
    listing = subprocess.run([binary, "plugin", "list", "--marketplace", "desk-local", "--json"],
                             capture_output=True, check=True, timeout=25)
    plugin, = (item for item in json.loads(listing.stdout)["installed"]
               if item["pluginId"] == "project-desk@desk-local" and item["installed"] is True)
    version = plugin["version"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError
    bundle = home / "plugins/cache/desk-local/project-desk" / version
    scripts = bundle / "skills/coordinator/scripts"
    manifest = bundle / "plugin.json"
    for path in (manifest, scripts / "desk_entry.py"):
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError
    info = json.loads(manifest.read_bytes())
    if info["name"] != "project-desk" or info["version"] != version:
        raise ValueError
    return scripts


if __name__ == "__main__":
    if sys.argv[1:] not in (["enable"], ["open"], ["disable"]):
        raise SystemExit("Usage: entry.py enable|open|disable")
    try:
        sys.path.insert(0, str(installed()))
    except (OSError, RuntimeError, subprocess.SubprocessError, KeyError, ValueError, TypeError):
        raise SystemExit("Could not verify the local Project Desk installation. Check desk-local in Plugins.") from None
    import desk_entry
    desk_entry.main(sys.argv[1])
