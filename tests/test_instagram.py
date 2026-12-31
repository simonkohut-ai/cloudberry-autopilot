"""Offline tests of publishing when Instagram or the network fails. Every answer is simulated."""
import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as N

import requests

sys.path.insert(0, str(Path(__file__).parents[1]))
import bot
import instagram as api

TOKEN = "EAAsecretTOKEN1234567890"
CAPTION = "Text @cloudberry"
clock, slept, sent, live, state, broken = [0], [], [], [], {}, {}


def sleep(seconds):
    slept.append(seconds)
    clock[0] += seconds


api.time = N(sleep=sleep, monotonic=lambda: clock[0])


def answer(data, status=200):
    r = requests.Response()
    r.status_code, r._content = status, (data if isinstance(data, str) else json.dumps(data)).encode()
    return r


def meta(code, subcode=None, status=400, transient=False, message="Fatal", **more):
    return answer({"error": {"message": message, "code": code, "error_subcode": subcode, "is_transient": transient, **more}}, status)


def request(method, url, headers, timeout, params=None, data=None):
    """Instagram, in memory. broken[name] lists what goes wrong next at that call."""
    path = url.split("/v27.0/")[1]
    name = {"1784100077": "account", "1784100077/media": "list" if method == "GET" else "carousel" if "children" in data else "image",
            "1784100077/media_publish": "publish"}.get(path, "status")
    problem = broken[name].pop(0) if broken.get(name) else None
    late = isinstance(problem, tuple)           # (problem, "went out"): the post appears despite the error
    if name == "publish":
        sent.append(data["creation_id"])
        if problem is None or late:
            assert state[data["creation_id"]][0] == "FINISHED", "a container can be published only once"
            state[data["creation_id"]][0] = "PUBLISHED"
            live.append({"id": f"POST{len(live)}", "caption": state[data["creation_id"]][1]})
        problem = problem[0] if late else problem
    if isinstance(problem, Exception):
        raise problem
    if problem is not None:
        return problem
    if name == "account":
        return answer({"username": "cloudberry.digital"})
    if name == "list":
        return answer({"data": live})
    if name == "status":
        return answer({"status_code": state[path][0]})
    if name == "publish":
        return answer({"id": live[-1]["id"]})
    new = f"9000{len(state)}"
    state[new] = ["FINISHED", data.get("caption")]
    return answer({"id": new})


api.requests = N(request=request, **{k: getattr(requests, k) for k in ("RequestException", "Timeout", "ConnectionError", "exceptions")})


def post(ig=None, **problems):
    """Publish as bot.py does. Returns (post ID or None, error, printed)."""
    if ig is None:
        for box in (sent, live, state):
            box.clear()
        ig = api.Instagram(TOKEN, "1784100077", "v27.0")
    broken.clear()
    broken.update(problems)
    slept.clear()
    clock[0] = 0
    printed, error, found = io.StringIO(), None, None
    with contextlib.redirect_stdout(printed):
        try:
            found = api.retry(lambda: (ig.check("cloudberry.digital"), ig.publish(["1", "2"], CAPTION, ["a", "b"]))[1])
        except api.InstagramError as e:
            error = e
    assert TOKEN not in printed.getvalue() + str(error) + json.dumps(error.saved if error else {})
    post.ig = ig
    return found, error, printed.getvalue()


# --- which errors are temporary ---
real = dict(code=-1, subcode=2207032, message="Fatal", error_user_msg="Create media fail, please try to re-create media")
for args in ((400, -1, 2207032, False), (400, -2, 2207003, False), (400, 9004, 2207052, False), (400, 9007, 2207027, False),
             (400, -1, 2207001, False), (400, 24, 2207008, False), (500, None, None, None), (503, 2, None, True), (429, None, None, None),
             (403, 4, None, False), (400, 17, None, False), (400, 80002, None, False), (400, 613, 1996, False), (400, 100, None, True)):
    assert api.is_temporary(*args) is True, args
for args in ((400, 190, 463, False), (401, None, None, None), (500, 190, None, False), (400, 190, None, True), (403, 10, None, False),
             (403, 200, None, False), (400, 100, 33, False), (400, 100, None, False), (400, 4, 2207051, False), (400, 9, 2207042, False),
             (400, 25, 2207050, False), (400, 24, 2207006, False), (400, 36003, 2207009, False), (400, 36004, 2207010, False),
             (400, 36000, 2207004, False), (400, 1, 2207057, False), (400, 368, None, False), (404, None, None, None)):
    assert api.is_temporary(*args) is False, args

# --- a good day: no waiting ---
found, error, printed = post()
assert found == "POST0" and not error and not slept and not printed and len(sent) == 1

# --- the real error of 31 December 2026, once and all the time ---
found, error, printed = post(image=[meta(**real)])
assert found == "POST0" and slept == [30] and len(sent) == 1
assert "POST ID/media failed (HTTP 400, code -1, subcode 2207032): Fatal: Create media fail" in printed
found, error, _ = post(image=[meta(**real) for _ in range(9)])
assert not found and error.tries == 5 and slept == [30, 90, 180, 300] and not sent and not live
assert error.saved == {"call": "POST ID/media", "status": 400, "code": -1, "subcode": 2207032,
                       "message": "Fatal: Create media fail, please try to re-create media"}

# --- every temporary problem at every call ends in one post ---
for name in ("account", "list", "image", "status", "carousel", "publish"):
    for problem in (requests.Timeout(), requests.ConnectionError(), meta(2, status=500), answer("<html>Bad gateway", 502),
                    answer("not json"), meta(4, status=403), meta(-1, transient=True)):
        found, error, _ = post(**{name: [problem]})
        assert found == "POST0" and len(live) == 1 and not error, (name, problem)
found, error, _ = post(status=[answer({"status_code": "ERROR", "status": "2207052"})])
assert found and slept == [30], "a failed image download"
found, error, _ = post(status=[answer({"status_code": "ERROR", "status": "2207009"})])
assert not found and error.tries == 1 and error.saved["subcode"] == 2207009 and not sent

# --- it went out although the call failed: never a second post, also when Instagram lists it late ---
empty = lambda n: [answer({"data": []}) for _ in range(n)]
for problem in (requests.Timeout(), meta(2, status=500), meta(-1, 2207032), answer("not json")):
    for unseen in range(5):             # how often the list does not show it yet. The first look is before publishing.
        found, error, _ = post(publish=[(problem, "went out")], list=empty(1 + unseen))
        assert found == "POST0" and len(sent) == len(live) == 1, (problem, unseen)
found, error, _ = post(publish=[(requests.Timeout(), "went out")], list=empty(1) + [requests.Timeout()] * 3)
assert found == "POST0" and len(sent) == 1, "it cannot look, so it does not publish"
found, error, _ = post(publish=[(requests.Timeout(), "went out")], list=empty(20))
assert not found and "was sent (PUBLISHED)" in str(error) and len(sent) == len(live) == 1
later = post.ig.carousel                # the next run gets the container from post.json
ig = api.Instagram(TOKEN, "1784100077", "v27.0")
ig.carousel = later
found, error, _ = post(ig, list=empty(2))
assert found == "POST0" and len(sent) == 1

# --- it did not go out: the same container is used again, an expired one is made anew ---
found, error, _ = post(publish=[meta(2, status=500), requests.Timeout()])
assert found == "POST0" and len(live) == 1 and len(sent) == 3 and len(set(sent)) == 1
found, error, _ = post(publish=[meta(2, status=500)], status=[answer({"status_code": "FINISHED"}) for _ in range(3)] + [answer({"status_code": "EXPIRED"})])
assert found == "POST0" and len(live) == 1 and len(set(sent)) == 2

# --- token, permission and content errors: one try, at every call ---
for name in ("account", "list", "image", "status", "carousel", "publish"):
    for problem in (meta(190, 463), meta(10, status=403), meta(200, status=403), meta(100), meta(36003, 2207009), meta(4, 2207051), meta(9, 2207042)):
        found, error, printed = post(**{name: [problem] * 2})
        assert not found and error.tries == 1 and not error.temporary and not live and not printed and len(sent) <= 1, name
        assert all(s == 20 for s in slept)

# --- repeats never go on for ever ---
found, error, _ = post(status=[answer({"status_code": "IN_PROGRESS"}) for _ in range(500)])
assert not found and "took too long" in str(error) and sum(slept) < 25 * 60

# --- the token stays secret, also where Meta quotes it ---
for text in (f"Malformed access token {TOKEN}", f"line\n::error::{TOKEN} access_token=abcdefghijkl", "Bad EAAotherTOKEN99999999"):
    _, error, _ = post(account=[meta(190, message=text)])
    assert "***" in str(error) and "TOKEN" not in str(error) and "abcdefghijkl" not in str(error) and "\n" not in str(error)
_, error, _ = post(account=[requests.exceptions.InvalidHeader(TOKEN)])
assert error and not error.temporary

# --- bot.py: the container is remembered for the next run and removed after success ---
bot.instagram = lambda: api.Instagram(TOKEN, "1784100077", "v27.0")
os.environ.update(LIVE="true", IMAGE_BASE_URL="https://example.com/sha", GITHUB_RUN_ID="1")
with tempfile.TemporaryDirectory() as tmp:
    bot.ROOT = Path(tmp)
    bot.FOLDER = bot.ROOT / "posts" / bot.TODAY
    bot.FILE = bot.FOLDER / "post.json"
    bot.FOLDER.mkdir(parents=True)
    bot.CFG = dict(bot.CFG, paused=False)
    draft = {"topic": "T", "approved": True, "instagram_id": None, "images": 2, "full_caption": CAPTION, "alt_text": "a", "slides": [], "closing": "C"}
    bot.save(draft)
    for box in (sent, live, state, broken):
        box.clear()
    broken.update(publish=[(requests.Timeout(), "went out")], list=empty(20))
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            bot.publish()
            raise AssertionError("must report the failure")
        except api.InstagramError:
            pass
        kept = json.loads(bot.FILE.read_text(encoding="utf-8"))
        assert kept["container"] == sent[0] and not kept["instagram_id"] and bot.last_run()["instagram_error"]["tries"] == 5
        broken.update(list=empty(1))            # the next run also has to look twice
        bot.publish()
    assert json.loads(bot.FILE.read_text(encoding="utf-8")) == {**draft, "instagram_id": "POST0"}
    assert len(sent) == len(live) == 1 and bot.last_run()["result"] == "published" and TOKEN not in json.dumps(bot.last_run())

print("ALL INSTAGRAM TESTS PASSED")
