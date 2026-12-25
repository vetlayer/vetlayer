"""Random sessions driven through the real Recorder; every column checked against the files.

The seeds are fixed, so a failure repeats; `drive` works out from the recorder itself which
response it paired with which request."""

import random

import pytest
from index_sessions import dump
from recording import Session, tool

from vetlayer.index import reindex

NAMES = ["get_bike", "delete_ticket", "search_tickets", "list_parts", "frob"]


def listing(rng):
    chosen = rng.sample(NAMES, rng.randint(1, len(NAMES)))
    out = []
    for name in chosen:
        extra = {}
        if rng.random() < 0.4:
            extra["annotations"] = {
                "destructiveHint": rng.random() < 0.5,
                "readOnlyHint": rng.random() < 0.5,
            }
        out.append(tool(name, ["x"], **extra))
    return out


def drive(directory, rng):
    """Drive one session; return it and truth: request seq -> the paired response event."""
    s = Session(directory)
    rec = s.recorder
    outstanding = {}  # (requester, raw id) -> [request seq]
    truth = {}
    pending_replies = []  # (raw id, requester side)
    ids = list(range(1, 6)) + ["a", "b", 7]
    for _ in range(rng.randint(5, 60)):
        r = rng.random()
        if r < 0.1:
            rid = rng.choice(ids)
            s.client({"jsonrpc": "2.0", "id": rid, "method": "tools/list"})
            outstanding.setdefault(("client", rid), []).append(rec._seq)
            s.server({"jsonrpc": "2.0", "id": rid, "result": {"tools": listing(rng)}})
            outstanding[("client", rid)].pop()
        elif r < 0.45:
            rid = rng.choice(ids)
            name = rng.choice(NAMES + ["unknown_tool"])
            seq = rec._seq
            s.client(
                {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "method": "tools/call",
                    "params": {"name": name, "arguments": {"x": rng.randint(0, 3)}},
                }
            )
            outstanding.setdefault(("client", rid), []).append(seq)
            pending_replies.append((rid, "client"))
        elif r < 0.55:
            rid = rng.choice(ids)
            outstanding.setdefault(("server", rid), []).append(rec._seq)
            s.server(
                {"jsonrpc": "2.0", "id": rid, "method": "sampling/createMessage", "params": {}}
            )
            pending_replies.append((rid, "server"))
        elif r < 0.9 and pending_replies:
            rid, requester = pending_replies.pop(rng.randrange(len(pending_replies)))
            sender = "server" if requester == "client" else "client"
            if rng.random() < 0.1:
                sender = requester  # a response from the wrong side
            kind = rng.random()
            if kind < 0.5:
                msg = {"jsonrpc": "2.0", "id": rid, "result": {"content": []}}
            elif kind < 0.75:
                msg = {"jsonrpc": "2.0", "id": rid, "result": {"isError": True, "content": []}}
            else:
                msg = {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "error": {"code": -rng.randint(1, 40000), "message": "m"},
                }
            s.mono.value += rng.random()
            seq = rec._seq
            if sender == "client":
                s.client(msg)
            else:
                s.server(msg)
            event = [e for e in s.events() if e["seq"] == seq][0]
            real_requester = "client" if sender == "server" else "server"
            waiting = outstanding.get((real_requester, rid), [])
            if "unpaired" not in event:
                assert len(waiting) == 1, (waiting, event)
                truth[waiting[0]] = event
            if waiting:
                waiting.pop()
        elif r < 0.903:
            s.client({"jsonrpc": "2.0", "id": 1})  # a gap on the client side
        else:
            s.client({"jsonrpc": "2.0", "method": "notifications/progress"})
    if rng.random() < 0.8:
        s.close(rng.choice(["close", "timeout", "error"]))
    return s, truth


def flag(value):
    return {"write": 1, "read": 0}.get(value) if isinstance(value, str) else None


SEEDS = range(40)


@pytest.mark.parametrize("seed", SEEDS)
def test_every_column_agrees_with_the_files(tmp_path, seed):
    rng = random.Random(seed)
    sessions = []
    for _ in range(rng.randint(1, 4)):
        s, truth = drive(tmp_path, rng)
        sessions.append((s, truth))
    result = reindex(tmp_path)
    db = dump(tmp_path / "index.db")
    assert result.lines_skipped == 0 and result.files_skipped == 0
    calls = {(r["session"], r["seq"]): r for r in db["calls"]}
    expected_tools = {}
    for s, truth in sessions:
        events = s.events()
        sid = s.recorder.session_id
        requests = [
            e
            for e in events
            if e["kind"] == "request" and e["from"] == "client" and e["method"] == "tools/call"
        ]
        mine = {k: v for k, v in calls.items() if k[0] == sid}
        assert sorted(k[1] for k in mine) == [e["seq"] for e in requests]
        for req in requests:
            row = mine[(sid, req["seq"])]
            assert row["tool"] == req["tool"]
            assert row["t"] == req["t"] and row["args_hash"] == req.get("args_hash")
            assert row["is_write"] == flag(req.get("class"))
            resp = truth.get(req["seq"])
            if resp is None:
                assert (row["ok"], row["ms"], row["bytes"], row["error_code"]) == (None,) * 4, req
            else:
                code = (
                    resp["error"]["code"]
                    if not resp["ok"] and isinstance(resp.get("error"), dict)
                    else None
                )
                assert (row["ok"], row["ms"], row["bytes"], row["error_code"]) == (
                    int(resp["ok"]),
                    resp.get("ms"),
                    resp["bytes"],
                    code,
                )
            t = expected_tools.setdefault(
                row["tool"],
                {"calls": 0, "errors": 0, "stamps": [], "listed": 0, "listing": None, "call": None},
            )
            t["calls"] += 1
            t["errors"] += row["ok"] == 0
            t["stamps"].append(req["t"])
            key = (req["t"], sid, req["seq"])
            if t["call"] is None or key > t["call"][0]:
                t["call"] = (key, flag(req.get("class")))
        for ev in events:
            if ev["kind"] == "tools" and isinstance(ev["tools"], list):
                for entry in ev["tools"]:
                    t = expected_tools.setdefault(
                        entry["name"],
                        {
                            "calls": 0,
                            "errors": 0,
                            "stamps": [],
                            "listed": 0,
                            "listing": None,
                            "call": None,
                        },
                    )
                    t["listed"] = 1
                    t["stamps"].append(ev["t"])
                    key = (ev["t"], sid, ev["seq"])
                    if t["listing"] is None or key > t["listing"][0]:
                        t["listing"] = (key, flag(entry["class"]))
        [srow] = [r for r in db["sessions"] if r["id"] == sid]
        assert srow["tool_calls"] == len(mine)
        answers = [e for e in events if e["kind"] == "response"]
        assert srow["responses"] == len(answers)
        assert srow["unpaired"] == sum("unpaired" in e for e in answers)
        stopped = events[-1].get("pairing_stopped") if events[-1]["kind"] == "session_end" else None
        for side in ("client", "server"):
            cause = (stopped or {}).get(side)
            assert srow[f"pairing_stopped_{side}"] == (cause["cause"] if cause else None)
        assert srow["errors"] == sum(r["ok"] == 0 for r in mine.values())
        assert srow["started"] == events[0]["t"]
        assert srow["last_event"] == events[-1]["t"]
        end = events[-1] if events[-1]["kind"] == "session_end" else None
        assert srow["ended"] == (end and end["t"]) and srow["end_reason"] == (end and end["reason"])
    tools = {r["name"]: r for r in db["tools_seen"]}
    assert set(tools) == set(expected_tools)
    for name, t in expected_tools.items():
        row = tools[name]
        assert (row["calls"], row["errors"], row["listed"]) == (
            t["calls"],
            t["errors"],
            t["listed"],
        ), name
        assert (row["first_seen"], row["last_seen"]) == (min(t["stamps"]), max(t["stamps"]))
        want = t["listing"][1] if t["listing"] else (t["call"][1] if t["call"] else None)
        assert row["is_write"] == want, name
    assert sum(r["calls"] for r in db["tools_seen"]) == len(db["calls"])
    assert sum(r["errors"] for r in db["tools_seen"]) == sum(r["ok"] == 0 for r in db["calls"])
