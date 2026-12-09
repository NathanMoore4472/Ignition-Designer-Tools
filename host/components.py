"""Finds the components next to host/ and what each one gives the launcher.

A component is a top-level folder with a component.json, for example:

    {
      "name": "Perspective tools",
      "description": "Toolbar, zoom and custom props in the Perspective Designer",
      "scripts": "scripts",          # folder of .js files injected into every Designer page (CDP)
      "presets": "presets",          # folder the page scripts may read/write through the file bridge
      "services": ["trial_reset.py"],# Python services: run(stop, log) and/or a MENU dict
      "agents": ["module/build/Designer-Tools-agent.jar"]   # Java agent jars attached to every Designer
    }

Every key except "name" is optional, and paths are relative to the component's folder. A component
whose folder holds a file named ".disabled" is skipped, so you can turn one off without deleting it.
"""

import json
from pathlib import Path

HOST_DIR = Path(__file__).resolve().parent
ROOT = HOST_DIR.parent
MANIFEST = "component.json"


class Component:
    def __init__(self, folder: Path, data: dict):
        self.folder = folder
        self.name = data.get("name") or folder.name
        self.description = data.get("description", "")
        self.data = data

    def _path(self, key):
        value = self.data.get(key)
        return (self.folder / value) if value else None

    @property
    def scripts_dir(self):
        return self._path("scripts")

    @property
    def presets_dir(self):
        return self._path("presets")

    @property
    def services(self):
        return [self.folder / s for s in self.data.get("services", [])]

    @property
    def agents(self):
        return [self.folder / a for a in self.data.get("agents", [])]

    def __repr__(self):
        return f"Component({self.name!r}, {self.folder.name})"


def find(log=print) -> list:
    """All enabled components, sorted by folder name."""
    found = []
    for manifest in sorted(ROOT.glob(f"*/{MANIFEST}")):
        folder = manifest.parent
        if (folder / ".disabled").exists():
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            log(f"[Components] {folder.name}/{MANIFEST} can't be read: {e}")
            continue
        found.append(Component(folder, data))
    return found


def script_dirs(log=print) -> list:
    return [c.scripts_dir for c in find(log) if c.scripts_dir and c.scripts_dir.is_dir()]


def presets_dir(log=print):
    """The first component's presets folder (the page scripts' file bridge only serves one)."""
    for c in find(log):
        if c.presets_dir:
            return c.presets_dir
    return None


def agent_jars(log=print) -> list:
    """Agent jars that exist right now (a jar missing during a rebuild is simply skipped)."""
    return [a for c in find(log) for a in c.agents if a.is_file()]


def service_files(log=print) -> list:
    return [s for c in find(log) for s in c.services if s.is_file()]


if __name__ == "__main__":
    for c in find():
        print(f"{c.folder.name:20} {c.name}: scripts={c.scripts_dir} presets={c.presets_dir} "
              f"services={[s.name for s in c.services]} agents={[str(a) for a in c.agents]}")
