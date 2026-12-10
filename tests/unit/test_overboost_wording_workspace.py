"""
Stored state keeps working with no migration: a filter on the take-off
power time limit, and its Journal entry, written under the old label
("Overboost …"), read with the profile's name the next time they render.
The filter and the entry key on the id `overboost`, which never changes.
"""
from slingology_eis import workspace as ws

from .test_server import _import_oil_temp_flight, _node_host, isolated_packaged_home, registry_server, rpc  # noqa: F401

_OLD_LABEL = "Overboost (max continuous block)"
_NEW_LABEL = "Take-off power time limit (max continuous block)"


def _ws_dir():
    reg = ws.load_registry(ws.resolve_registry_path())
    return ws.resolve_workspaces_root() / reg.workspaces[0].id


def test_a_912is_overboost_filter_made_under_the_old_label_reads_with_the_new_one(registry_server):
    url = registry_server
    rpc(url, "create_workspace", {"name": "Test", "engine_model": "912iS"})
    _import_oil_temp_flight(url, 1, 180)

    # As the old code wrote them: the filter keyed on the id, its Journal
    # entry's title carrying the label of the day.
    saved = ws.save_filter(_ws_dir(), {
        "target": {"kind": "limit", "limit_id": "overboost"},
        "magnitude": {"mode": "absolute", "value": 20}, "note": "long climb-out at a hot field",
    })
    ws.upsert_journal_entry(_ws_dir(), kind="limit_filter", ref_id=saved["id"],
                            what=f"Filter: {_OLD_LABEL}", where={"target": saved["target"]})

    [entry] = rpc(url, "list_filters", {})["result"]["filters"]
    assert entry["filter"]["target"] == {"kind": "limit", "limit_id": "overboost"}
    assert entry["limit"]["label"] == _NEW_LABEL
    assert entry["target_label"] == _NEW_LABEL

    journal = rpc(url, "get_journal", {})["result"]["entries"]
    [filter_entry] = [e for e in journal if e["kind"] == "limit_filter"]
    assert filter_entry["what"] == f"Filter: {_NEW_LABEL}"
    assert "boost" not in repr(filter_entry).replace("overboost", "").lower()
