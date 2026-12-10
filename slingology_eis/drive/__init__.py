"""
Drive-synced workspaces (Spec 17): the pilot's own Google Drive as a mirror
of the workspaces they choose to sync, across their own machines.

- `oauth`   — the installed-app OAuth flow (`drive.file` scope) and the one
              local token file the local server and the Claude Desktop/MCP
              extension share (§7).
- `backend` — the few Drive operations sync needs, behind one interface:
              the Drive REST API, or a folder that stands in for Drive in
              tests and development.
- `source`  — the Drive-backed `LogSource` (Spec 04 v1.2): logs read from the
              shared pool, fetched lazily, one at a time, kept once fetched.
- `sync`    — the Drive layout (§5), link/unlink, pull, push with
              optimistic concurrency (§9), discovery on a new device (§10).

Drive is never required: nothing here runs unless a workspace is linked,
and every failure to reach Drive leaves the local workspace as it was.
"""
