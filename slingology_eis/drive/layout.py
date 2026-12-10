"""
Where things are in the pilot's Drive (Spec 17 §5), and which logs a
workspace's Drive folder may serve.

    SlingologyEIS/          the app folder (appProperties.eis_kind = "app")
      logs/                 the shared pool, one file per fingerprint
      workspaces/<id>/      one folder per synced workspace

Folder ids are looked up once per backend and kept for the process.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .backend import DriveBackend

APP_FOLDER = "SlingologyEIS"
LOGS_FOLDER = "logs"
WORKSPACES_FOLDER = "workspaces"
APP_KIND = "eis_kind"
# This machine's record of a workspace's sync (sync.py); local, never exported.
STATE_FILE = "drive_sync.json"


@dataclass(frozen=True)
class Layout:
    app_id: str
    logs_id: str
    workspaces_id: str


_LAYOUTS: dict[str, Layout] = {}


def _layout_key(b: DriveBackend) -> str:
    return str(getattr(b, "folder", None) or type(b).__name__)


def find_folder(b: DriveBackend, parent: str, name: str, create: bool, props: dict):
    hits = b.list_children(parent, name=name, folders_only=True)
    if hits:
        # Two machines creating a folder at the same moment would make two;
        # every machine then settles on the same one.
        return min(hits, key=lambda f: f.id)
    if not create:
        return None
    return b.create_folder(name, parent, props)


def layout(b: DriveBackend, create: bool = True) -> Optional[Layout]:
    key = _layout_key(b)
    if key in _LAYOUTS:
        return _LAYOUTS[key]
    app = find_folder(b, b.root, APP_FOLDER, create, {APP_KIND: "app"})
    if app is None:
        return None
    logs = find_folder(b, app.id, LOGS_FOLDER, create, {APP_KIND: "pool"})
    wss = find_folder(b, app.id, WORKSPACES_FOLDER, create, {APP_KIND: "workspaces"})
    if logs is None or wss is None:
        return None
    _LAYOUTS[key] = Layout(app.id, logs.id, wss.id)
    return _LAYOUTS[key]


def forget_layouts() -> None:
    _LAYOUTS.clear()


def pool_id(b: DriveBackend) -> str:
    return layout(b).logs_id


def referenced_keys(ws_dir: Path) -> set[str]:
    """The fingerprints a workspace's Drive folder may serve: those of the
    Drive manifest it last synced with — none for one that never synced."""
    try:
        return set(json.loads((Path(ws_dir) / STATE_FILE).read_text()).get("keys") or [])
    except (OSError, ValueError):
        return set()
