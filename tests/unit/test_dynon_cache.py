"""D23 (issue #3): the SkyView parse cache and its anchor memo under the
server's one-thread-per-request model. Each race is forced to happen at a
chosen point rather than left to chance. Synthetic logs only."""
from __future__ import annotations

import threading
import time

from slingology_eis import loader as L

from .test_dynon_loader import NAME, _csv, _session


def _file(k: int) -> bytes:
    """Three power cycles; k makes each file's bytes (and dates) its own."""
    return _csv(_session(60, anchor=f"2026-12-1{k} 13:00:00"), _session(40, anchor=f"2026-12-1{k} 15:00:00"),
                _session(30 + k, anchor=f"2026-12-1{k} 16:00:00"))


class _Interleaved(dict):
    """A cache that, at the owner thread's first lookup, lets another thread
    run before it answers: the switch the interpreter may make between two
    unlocked steps (check, then read). Where the lookup holds the lock, the
    other thread waits for it and the owner carries on after a moment."""

    def __init__(self, contents, owner, other):
        super().__init__(contents)
        self.owner, self.other, self.thread = owner, other, None

    def _switch(self):
        if self.thread is None and threading.current_thread() is self.owner:
            self.thread = threading.Thread(target=self.other)
            self.thread.start()
            self.thread.join(timeout=0.3)

    def __contains__(self, k):
        found = super().__contains__(k)
        self._switch()
        return found

    def get(self, k, default=None):
        found = super().get(k, default)
        self._switch()
        return found

    def __getitem__(self, k):
        self._switch()
        return super().__getitem__(k)


def _interleave(monkeypatch, other):
    cache = _Interleaved(L._DYNON_CACHE, threading.current_thread(), other)
    monkeypatch.setattr(L, "_DYNON_CACHE", cache)
    return cache


def test_a_cache_hit_survives_another_thread_publishing_a_different_file(monkeypatch):
    a, b = _file(1), _file(2)
    parsed_a = L._dynon_parse(a)                      # cached
    got = {}
    cache = _interleave(monkeypatch, lambda: got.setdefault("b", L._dynon_parse(b)))
    assert L._dynon_parse(a) is parsed_a              # unlocked: KeyError, the entry cleared mid-hit
    cache.thread.join()
    assert list(cache.values()) == [got["b"]] and len(got["b"].sessions) == 3


def test_a_file_s_sessions_are_not_lost_to_a_concurrent_parse(monkeypatch):
    # The symptom: log_units turned the KeyError into "one unit, the whole
    # file", so a pending row (or the scan) saw the wrong log units.
    a, b = _file(1), _file(2)
    expected = L.log_units(a, NAME)
    assert len(expected) == 3
    cache = _interleave(monkeypatch, lambda: L.log_units(b, NAME))
    assert L.log_units(a, NAME) == expected
    cache.thread.join()


def test_threads_parsing_one_file_at_once_share_one_parse(monkeypatch):
    a = _file(3)
    L._DYNON_CACHE.clear()
    both_parsing = threading.Barrier(2, timeout=5)
    real = L._parse_dynon_bytes

    def parse(data):
        both_parsing.wait()                           # both have missed the cache
        return real(data)
    monkeypatch.setattr(L, "_parse_dynon_bytes", parse)
    got = []
    threads = [threading.Thread(target=lambda: got.append(L._dynon_parse(a))) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(got) == 2 and got[0] is got[1]


def test_threads_anchoring_one_parse_at_once_share_one_memo(monkeypatch):
    p = L._parse_dynon_bytes(_file(4))                # a parse of its own, memo empty
    both_computing = threading.Barrier(2, timeout=5)
    real = L._compute_session_anchors

    def compute(parse, name_date):
        both_computing.wait()
        out = real(parse, name_date)
        if threading.current_thread().name == "late":
            time.sleep(0.1)                           # publishes after the other has returned
        return out
    monkeypatch.setattr(L, "_compute_session_anchors", compute)
    got = {}
    threads = [threading.Thread(target=lambda n=n: got.__setitem__(n, L._session_anchors(p, NAME)), name=n)
               for n in ("early", "late")]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert got["early"] is got["late"] is p.anchors[L.dynon_name_info(NAME)["date"]][0]


def test_many_threads_over_several_files_agree_with_one_thread():
    files = [_file(k) for k in range(3)]
    serial = [(L.log_units(d, NAME), L.log_unit_dates(d, NAME)) for d in files]
    problems = []

    def work(i):
        for n in range(8):
            k = (i + n) % 3
            try:
                if (L.log_units(files[k], NAME), L.log_unit_dates(files[k], NAME)) != serial[k]:
                    problems.append("wrong result")
            except Exception as e:                    # noqa: BLE001
                problems.append(repr(e))
    threads = [threading.Thread(target=work, args=(i,)) for i in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert problems == []
