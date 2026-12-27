#!/usr/bin/env python3
"""Tests for the prompt rating buttons: scripts/prompt_ratings.py, and live_relay.py's list of recent prompts and its
/live/rate endpoint. Standard library only, no GPU, no network (one local test server on a free port).

  python3 -I -W ignore dev/tests/test_ratings.py SCRATCH_DIR
"""
from __future__ import annotations

import http.client
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import prompt_ratings as R  # noqa: E402
import live_director as D  # noqa: E402
import live_relay as LR  # noqa: E402

failures = 0


def check(name, ok, detail=""):
    global failures
    print(f"{name}: {'PASS' if ok else 'FAIL'} {detail}", flush=True)
    failures += 0 if ok else 1


def rec(aired_id, rating, text, full=False, mode="real", at="2026-12-27T00:00:00Z", **kw):
    return {"aired_id": aired_id, "rating": rating, "text": text, "full": full, "mode": mode, "rated_at": at,
            "name": kw.pop("name", text), "kind": kw.pop("kind", "user"), "source": "live bench", **kw}


def test_store(tmp: Path):
    print("== 1. the ratings file")
    s = R.Store(tmp / "r1.json")
    c = s.rate(rec("a1", "good", "She waves at the camera."))
    check("1a first rating saved", c == {"good": 1, "acceptable": 0, "bad": 0} and (tmp / "r1.json").exists(), c)
    check("1b readable copies written", (tmp / "r1.md").exists() and (tmp / "r1.html").exists())
    c = s.rate(rec("a1", "bad", "She waves at the camera."))
    data = s.load()
    check("1c a second click on the same showing replaces it", len(data["ratings"]) == 1 and c["bad"] == 1, c)
    c = s.rate(rec("a1", "none", "She waves at the camera."))
    check("1d none clears it", s.load()["ratings"] == [] and sum(c.values()) == 0, c)
    s.rate(rec("a2", "good", "She waves at the camera."))
    c = s.rate(rec("a3", "acceptable", "she  WAVES at the camera"))
    check("1e same words (case, spaces, full stop) count as one prompt", c == {"good": 1, "acceptable": 1, "bad": 0}, c)
    c = s.rate(rec("a4", "bad", "She waves at the camera.", full=True))
    check("1f the same words as the whole prompt are a different prompt", c == {"good": 0, "acceptable": 0, "bad": 1}, c)
    recs = [rec("x", "good", "t", at="2026-12-27T00:00:01Z"), rec("y", "bad", "t", at="2026-12-27T00:00:02Z"),
            rec("z", "good", "t", at="2026-12-27T00:00:03Z")]
    check("1g overall: the most common", R.overall(recs) == "good")
    check("1h overall: a tie goes to the latest", R.overall(recs[:2]) == "bad")
    s.rate(rec("f1", "good", "Fake only prompt.", mode="fake"))
    counts = s.counts()
    md = (tmp / "r1.md").read_text()
    check("1i stand-in model ratings saved but left out of the summary",
          len(s.load()["ratings"]) == 4 and R.prompt_key("Fake only prompt.") not in counts
          and "Fake only prompt" not in md and "(1 of them)" in md, list(counts))
    for bad, why in ((rec("b", "great", "x"), "unknown rating"), (rec("b", "good", "  "), "no text")):
        try:
            s.rate(bad)
            check(f"1j refuses {why}", False)
        except ValueError:
            check(f"1j refuses {why}", True)
    check("1k no temporary file left", not any(p.name.endswith(".tmp") for p in tmp.iterdir()))
    s.rate(rec("h1", "bad", 'She says <script>alert("x")</script> & waves'))
    page = (tmp / "r1.html").read_text()
    check("1l the html page escapes prompt text", "<script>" not in page and "&lt;script&gt;" in page)
    check("1m md sections", "## Good (" in md and "## Acceptable (" in md and "## Bad (" in md)
    (tmp / "r2.json").write_text('{"ratings": [')
    before = (tmp / "r2.json").read_text()
    try:
        R.Store(tmp / "r2.json").rate(rec("c", "good", "x"))
        check("1n a damaged file is refused", False)
    except ValueError as exc:
        check("1n a damaged file is refused, and left as it is", (tmp / "r2.json").read_text() == before, exc)
    s3 = R.Store(tmp / "r3.json")
    R.seed(s3)
    R.seed(s3)
    data = s3.load()
    keys = sorted(r["key"] for r in data["ratings"])
    check("1o the earlier verdicts seed once (repeating replaces them)",
          len(data["ratings"]) == len(R.SEEDS) and len(data["earlier_notes"]) == len(R.EARLIER_NOTES), keys)
    md3 = (tmp / "r3.md").read_text()
    good = md3.split("## Good")[1].split("## Acceptable")[0]
    check("1p seeds land in their sections", "touches her hair" in good and "tucks her hair" not in good)
    check("1q the default file's copies go to the project and the gallery",
          R.default_paths(R.JSON_PATH) == (R.MD_PATH, R.HTML_PATH))


def args(tmp: Path, ratings: Path):
    return SimpleNamespace(max_fps=25.0, target_buffer=5.0, ratings=str(ratings), runs=str(tmp / "runs"),
                           ffmpeg="ffmpeg")


def header(session, chunk, kind, key, label, action, part, **kw):
    return {"t": "chunk", "session": session, "chunk": chunk, "frame0": 0,
            "entry": {"chunk": chunk, "kind": kind, "key": key, "label": label, "action": action, "part": list(part),
                      "user_id": kw.get("user_id"), "seconds": kw.get("seconds"), "full": kw.get("full", False)}}


def test_relay(tmp: Path):
    print("== 2. the relay's list of recent prompts")
    st = LR.State(args(tmp, tmp / "relay.json"))
    st.pod_mode = "real"
    st.seeds[1] = 420
    lab = "idle: tucks her hair behind her ear"
    act = "She tucks a strand of hair behind her ear with one hand, then lowers her hand."
    for k, part in ((5, (2, 3)), (6, (3, 3))):     # the relay started in the middle of a mannerism
        st._note_aired(header(1, k, "mannerism", "hair_tuck", lab, act, part))
    check("2a a block is one entry, even when first seen mid-block", len(st.aired) == 1
          and st.aired[0]["chunk"] == 4 and st.aired[0]["name"] == "tucks her hair behind her ear", st.aired[0]["chunk"])
    st._note_aired(header(1, 7, "calm", "calm", "calm: relaxed, watching her screen", "She sits relaxed.", (1, 2)))
    st._note_aired(header(1, 8, "calm", "calm", "calm: relaxed, watching her screen", "She sits relaxed.", (2, 2)))
    st._note_aired(header(1, 9, "user", "user-1", 'YOUR PROMPT #1 (5 s): "She waves."', "She waves.", (1, 4),
                          user_id=1, seconds=5, full=False))
    view = st.aired_view()
    check("2b newest first; only the newest is on screen", [a["kind"] for a in view] == ["user", "calm", "mannerism"]
          and [a["on_screen"] for a in view] == [True, False, False])
    check("2c a typed prompt keeps its duration and text", view[0]["seconds"] == 5 and view[0]["name"] == "She waves.")
    out = st.rate_prompt(view[2]["aired_id"], "acceptable")
    data = st.ratings.load()
    r0 = data["ratings"][0]
    check("2d a rating is saved with where it came from", out["ok"] and r0["rating"] == "acceptable"
          and r0["seed"] == 420 and r0["mode"] == "real" and r0["key"] == "hair_tuck" and r0["session"] == 1, r0)
    view = st.aired_view()
    check("2e the page sees the rating and the prompt's counts",
          view[2]["rating"] == "acceptable" and view[2]["counts"]["acceptable"] == 1)
    check("2f the recording panel shows it", "RATED ACCEPTABLE: tucks her hair" in st.panel_tuple()[6])
    st.rate_prompt(view[2]["aired_id"], "good")
    check("2g changing it replaces it", len(st.ratings.load()["ratings"]) == 1
          and st.aired_view()[2]["rating"] == "good")
    try:
        st.rate_prompt("nope", "good")
        check("2h an unknown prompt is refused", False)
    except KeyError:
        check("2h an unknown prompt is refused", True)
    st._note_aired(header(2, 0, "calm", "calm", "calm: relaxed", "She sits relaxed.", (1, 3)))
    check("2i a new session's chunk 0 is a new showing", len(st.aired) == 4)
    first = st.aired[0]["aired_id"]
    for k in range(1, 20):
        st._note_aired(header(2, k, "calm" if k % 2 else "mannerism", "x", f"l{k}", f"a{k}", (1, 1)))
    try:
        st.rate_prompt(first, "good")
        check("2j old ones scroll out of the list", False)
    except KeyError:
        check("2j old ones scroll out of the list (16 kept)", len(st.aired) == 16)
    check("2k the page gets 8", len(st.aired_view()) == 8)
    st.recorder.on, st.recorder.name, st.recorder.n = True, "live_test", 250
    st._note_aired(header(2, 30, "user", "user-2", "YOUR PROMPT #2", "She stretches.", (1, 1), user_id=2, seconds=1))
    check("2l a showing during a recording notes where it is in it",
          st.aired[-1]["recording"] == {"name": "live_test", "at_s": 10.0})
    st.recorder.on = False
    st2 = LR.State(args(tmp, tmp / "relay.json"))
    check("2m a relay restart reads the counts back", st2.rating_counts.get(R.prompt_key(act)) ==
          {"good": 1, "acceptable": 0, "bad": 0})
    (tmp / "broken.json").write_text("not json")
    st3 = LR.State(args(tmp, tmp / "broken.json"))
    check("2n a damaged file doesn't stop the relay", st3.rating_counts == {}
          and any("can't be read" in l["text"] for l in st3.logs))
    try:
        r = st3.rate()        # the player's playback rate (a clash with the rating method broke playback once)
        check("2o the playback rate still works", isinstance(r, float) and 5.0 <= r <= 25.0, r)
    except TypeError as exc:
        check("2o the playback rate still works", False, exc)


class Link:
    connected = False

    def send(self, header, droppable=False):
        return False


def post(port, path, body, page=True):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    hdr = {"Content-Type": "application/json", **({"X-Live-Page": "1"} if page else {})}
    c.request("POST", path, json.dumps(body), hdr)
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"{}")


def test_http(tmp: Path):
    print("== 3. the /live/rate endpoint")
    st = LR.State(args(tmp, tmp / "http.json"))
    st.link = Link()
    st._note_aired(header(1, 3, "mannerism", "head_tilt", "idle: tilts her head and smiles", "She tilts her head.", (1, 2)))
    aid = st.aired[-1]["aired_id"]
    LR.Handler.state = st
    srv = LR.ThreadingHTTPServer(("127.0.0.1", 0), LR.Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        check("3a only from the live page", post(port, "/live/rate", {"aired_id": aid, "rating": "good"}, page=False)[0] == 403)
        code, j = post(port, "/live/rate", {"aired_id": aid, "rating": "good"})
        check("3b saved", code == 200 and j["counts"]["good"] == 1 and (tmp / "http.json").exists(), j)
        check("3c unknown showing: 404", post(port, "/live/rate", {"aired_id": "zz", "rating": "good"})[0] == 404)
        check("3d bad rating: 400", post(port, "/live/rate", {"aired_id": aid, "rating": "meh"})[0] == 400)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", "/live/status")
        stj = json.loads(c.getresponse().read())
        check("3e status lists it with its rating", stj["aired"][0]["rating"] == "good" and stj["aired"][0]["on_screen"])
        c.request("GET", "/live/")
        page = c.getresponse().read().decode()
        check("3f the page has the rating box", 'id="rates"' in page and "renderRates" in page and "/live/" in page)
        st.ratings = R.Store(tmp / "no_such_dir" / "x.json")
        code, j = post(port, "/live/rate", {"aired_id": aid, "rating": "bad"})
        check("3g a file that can't be written: 500 with the reason", code == 500 and "not saved" in j["error"], j)
    finally:
        srv.shutdown()
        srv.server_close()


def test_director():
    print("== 4. the director's entries carry duration and whole-prompt")
    d = D.Director(seed=1)
    d.add_user("She waves at the camera", 5, full=True)
    entries = [d.assign(k).as_dict() for k in range(8)]
    users = [e for e in entries if e["kind"] == "user"]
    idle = [e for e in entries if e["kind"] != "user"]
    check("4a typed prompt", users and all(e["seconds"] == 5 and e["full"] is True for e in users), users[:1])
    check("4b idle chunks", all(e["seconds"] is None and e["full"] is False for e in idle))


def main():
    tmp = Path(sys.argv[1])
    tmp.mkdir(parents=True, exist_ok=True)
    for name in ("store", "relay", "http"):
        (tmp / name).mkdir(exist_ok=True)
    test_store(tmp / "store")
    test_relay(tmp / "relay")
    test_http(tmp / "http")
    test_director()
    print("ALL PASS" if failures == 0 else f"{failures} FAILED")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
