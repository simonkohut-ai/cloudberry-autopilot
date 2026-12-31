"""Offline tests of the daily schedule: main and backup run, waiting, costs, alerts. No AI and no Instagram."""
import contextlib
import io
import itertools
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as N
from zoneinfo import ZoneInfo

import yaml

sys.path.insert(0, str(Path(__file__).parents[1]))
os.environ.update(LIVE="true", TRIGGER="schedule", IMAGE_BASE_URL="https://example.com/sha")
import bot
import design
import instagram as api
import photos
import writer

ZONE, NEWS = ZoneInfo("Europe/Bratislava"), bot.config("news")
instagram, slept, runs = [], [], [0]            # captions on Instagram, seconds waited, number of runs
world = {}                                      # what goes wrong in the simulated run


class FakeInstagram:
    carousel = None

    def check(self, username):
        assert username == "cloudberry.digital"

    def publish(self, urls, caption, alts):
        if caption in instagram:                # the real class looks there first too, see test_flow.py
            return f"ID{instagram.index(caption)}"
        if world.get("errors"):
            raise world["errors"].pop(0)
        if world.get("instagram") == "down":
            raise RuntimeError("Instagram said no")
        instagram.append(caption)
        if world.get("instagram") == "posted, but error":
            raise RuntimeError("timeout")
        return f"ID{len(instagram) - 1}"


def write_news(cfg, today, old, reject):
    writer.TOTAL["cost"] += world.get("cost", 0.2)
    world["writes"] = world.get("writes", 0) + 1
    if world.get("ai"):
        raise world["ai"]
    if world.get("no story"):
        raise writer.SkipPost("no story passed the checks")
    return {"topic": f"Topic {today}", "cover_title": "T", "slides": [], "closing": "C"}


def render(cfg, post, folder, photo):
    folder.mkdir(parents=True, exist_ok=True)
    return 2


writer.write_news, writer.full_caption, design.render = write_news, lambda cfg, post: post["topic"], render
photos.alt_text = lambda *a: "alt"
real_find, photos.find = photos.find, lambda *a: (None, None)
bot.instagram, bot.time = FakeInstagram, N(sleep=slept.append)
api.time = N(sleep=slept.append, monotonic=lambda: 0)


def at(day, clock):
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=ZONE)


def run(day, clock, trigger="schedule", stop_before=None, live=True, **problems):
    """One workflow run with the steps and conditions of daily-post.yml. Returns (finished well, output)."""
    world.clear()
    world.update(problems)
    slept.clear()
    runs[0] += 1
    env = bot.ROOT / "env"
    env.write_text("")
    os.environ.update(TRIGGER=trigger, LIVE=str(live).lower(), GITHUB_RUN_ID=str(runs[0]), GITHUB_ENV=str(env))
    bot.now = lambda: at(day, clock)
    bot.TODAY = day
    bot.FOLDER = bot.ROOT / "posts" / day
    bot.FILE = bot.FOLDER / "post.json"
    printed, failed = io.StringIO(), False
    with contextlib.redirect_stdout(printed):
        bot.start()
        values = dict(line.split("=") for line in env.read_text().split())
        assert values["BOT_DATE"] == day
        if values["GO"] == "true":
            for step in (bot.create, *([bot.wait] if trigger in bot.DAILY else []), *([bot.publish] if live else [])):
                if step.__name__ == stop_before:
                    return False, printed.getvalue()        # the computer died: nothing more is saved
                try:
                    step()
                except Exception:
                    failed = True
                    break
            if live:
                try:
                    bot.report()
                except SystemExit:
                    failed = True
    return not failed, printed.getvalue()


def last():
    return json.loads((bot.ROOT / "posts" / "last-run.json").read_text(encoding="utf-8"))


@contextlib.contextmanager
def fresh(**config):
    """An empty repository in which yesterday, 9 January 2027, had a post."""
    instagram.clear()
    with tempfile.TemporaryDirectory() as tmp:
        bot.ROOT = Path(tmp)
        bot.CFG = {**NEWS, "paused": False, **config}
        old = bot.ROOT / "posts" / "2027-01-09" / "post.json"
        old.parent.mkdir(parents=True)
        old.write_text(json.dumps({"topic": "old", "instagram_id": "1"}), encoding="utf-8")
        yield


D, D2, D3 = "2027-01-10", "2027-01-11", "2027-01-12"

# --- the workflow file ---
flow = yaml.safe_load((Path(bot.__file__).parent / ".github/workflows/daily-post.yml").read_text(encoding="utf-8"))
assert flow[True]["schedule"] == [{"cron": "17 5 * * *", "timezone": "Europe/Bratislava"},
                                  {"cron": "47 6 * * *", "timezone": "Europe/Bratislava"}]
steps = {s.get("name"): s for s in flow["jobs"]["post"]["steps"]}
assert flow["concurrency"] == {"group": "daily-post", "queue": "max"}, "one at a time, and nobody loses the place in line"
assert flow["jobs"]["post"]["timeout-minutes"] >= 115
assert flow["jobs"]["post"]["steps"][0]["with"]["ref"] == "main", "a queued run must see what the run before it did"
order = list(steps)
assert (order.index("Put the images online") < order.index("Wait until the publishing time")
        < order.index("Publish to Instagram") < order.index("Remember how it went") < order.index("Tell the owner about problems"))
assert steps["Wait until the publishing time"]["if"] == "env.GO == 'true' && (github.event_name == 'schedule' || inputs.daily)"
inputs = flow[True]["workflow_dispatch"]["inputs"]
assert all(inputs[name]["type"] == "boolean" and inputs[name]["default"] is False for name in ("publish", "daily")) and len(inputs) == 2
assert flow["jobs"]["post"]["env"] == {
    "LIVE": "${{ github.event_name == 'schedule' || inputs.publish || inputs.daily }}",
    "TRIGGER": "${{ inputs.daily && 'external' || github.event_name }}"}
for name in ("Put the images online", "Publish to Instagram", "Remember how it went", "Tell the owner about problems"):
    assert "env.LIVE == 'true'" in steps[name]["if"] and "env.GO == 'true'" in steps[name]["if"]
for name in ("Remember how it went", "Tell the owner about problems"):
    assert steps[name]["if"].startswith("always()")
assert NEWS["publish_time"] == "06:00"

# --- waiting, in winter, in summer and on the days the clocks change ---
for day, offset in (("2027-01-10", 1), ("2027-07-10", 2), ("2027-03-28", 2), ("2027-10-31", 1)):
    bot.CFG, bot.TODAY = NEWS, day
    assert at(day, "05:17").utcoffset().total_seconds() == offset * 3600
    assert bot.seconds_left(at(day, "05:17")) == 43 * 60 and bot.seconds_left(at(day, "05:59:30")) == 30
    assert bot.seconds_left(at(day, "06:00")) == bot.seconds_left(at(day, "13:40")) == 0
    utc = datetime.fromisoformat(f"{day}T00:00").replace(tzinfo=timezone.utc)
    assert bot.seconds_left(utc) == (6 - offset) * 3600, "real time, not the clock on the wall"

# --- a normal day ---
with fresh():
    ok, _ = run(D, "05:19")
    assert ok and instagram == [f"Topic {D}"] and slept == [41 * 60]
    assert (last()["date"], last()["result"], last()["cost"], last()["problem"]) == (D, "published", 0.2, None)
    for clock in ("06:47", "14:00"):
        ok, out = run(D, clock)
        assert ok and "today is finished" in out and not world.get("writes") and len(instagram) == 1
    ok, _ = run(D, "15:00", trigger="workflow_dispatch")
    assert ok and len(instagram) == 1 and not world.get("writes"), "also a manual run never posts twice"
    ok, _ = run(D2, "05:17")
    assert ok and instagram == [f"Topic {D}", f"Topic {D2}"] and last()["costs"] == {"2027-01": 0.4}

# --- the main run never started, or both are late ---
with fresh():
    ok, _ = run(D, "06:47")
    assert ok and len(instagram) == 1 and slept == [0], "already later: publish at once"
    ok, out = run(D, "13:37")                   # the main run arrives after the backup
    assert ok and "today is finished" in out and len(instagram) == 1
with fresh():
    ok, out = run(D2, "01:37")                  # yesterday's run, more than 20 hours late
    assert ok and "yesterday's run" in out and not instagram and not world.get("writes")
    ok, _ = run(D2, "05:17", trigger="workflow_dispatch")
    assert ok and len(instagram) == 1 and not slept, "manual runs do not wait"

# --- started from outside with daily=true: the same rules as the schedule ---
with fresh():
    ok, _ = run(D, "05:20", trigger="external")
    assert ok and instagram == [f"Topic {D}"] and slept == [40 * 60] and last()["started_by"] == "external"
    for clock, trigger in (("06:01", "external"), ("06:47", "schedule"), ("13:37", "schedule"), ("23:59", "external")):
        ok, out = run(D, clock, trigger=trigger)
        assert ok and "today is finished" in out and not world.get("writes") and not slept and len(instagram) == 1
    ok, out = run(D2, "01:37", trigger="schedule")
    assert ok and "yesterday's run" in out and len(instagram) == 1
with fresh(paused=True):
    ok, out = run(D, "05:20", trigger="external")
    assert ok and "Paused" in out and not instagram and not world.get("writes")
with fresh():
    ok, _ = run(D, "09:12", trigger="external")
    assert ok and slept == [0] and len(instagram) == 1, "a late start publishes at once"
# Every order of the three starters, after every way the first one can end: one post, or none after "no story".
for order in itertools.permutations(("external", "schedule", "schedule")):
    for problem in ({}, {"no story": True}, {"ai": RuntimeError()}, {"instagram": "down"}, {"instagram": "posted, but error"},
                    {"stop_before": "create"}, {"stop_before": "publish"}):
        with fresh():
            run(D, "05:17", trigger=order[0], **problem)
            run(D, "06:47", trigger=order[1])
            quiet = not world.get("writes")
            run(D, "13:37", trigger=order[2])
            assert len(instagram) == (0 if "no story" in problem else 1), (order, problem)
            assert not world.get("writes") and (quiet or "ai" in problem or problem.get("stop_before") == "create")
# Overlap: should another run ever publish while this one waits, the state read after the wait stops the second post.
with fresh():
    original = bot.wait

    def overtaken():
        bot.save(dict(json.loads(bot.FILE.read_text(encoding="utf-8")), instagram_id="other run"))
        instagram.append("from the other run")
    bot.wait = overtaken
    ok, out = run(D, "05:20", trigger="external")
    bot.wait = original
    assert ok and "Already published today" in out and instagram == ["from the other run"]
# Today, 29 December 2026, already has its post in the repository.
with fresh():
    real = Path(bot.__file__).parent / "posts" / "2026-12-29" / "post.json"
    today = bot.ROOT / "posts" / "2026-12-29" / "post.json"
    today.parent.mkdir()
    today.write_bytes(real.read_bytes())
    for clock in ("16:00", "17:17", "23:59"):
        ok, out = run("2026-12-29", clock, trigger="external")
        assert ok and "today is finished" in out and not world.get("writes") and not instagram
    assert today.read_bytes() == real.read_bytes() and not (bot.ROOT / "posts" / "last-run.json").exists()

# --- no story: a warning, no second run. Two days in a row: a problem ---
with fresh():
    ok, out = run(D, "05:17", **{"no story": True})
    assert ok and "::warning::No post today" in out and last()["result"] == "no story"
    ok, out = run(D, "06:47")
    assert ok and not world.get("writes") and not instagram, "the backup must not try again after 'no story'"
    ok, out = run(D2, "05:17", **{"no story": True})
    assert not ok and "::error::no post two days in a row" in out and last()["result"] == "no story"
    ok, _ = run(D2, "06:47")
    assert ok and not world.get("writes"), "one e-mail is enough"
    ok, _ = run(D3, "05:17")
    assert ok and len(instagram) == 1 and last()["problem"] is None

# --- the main run crashed: the owner hears of it, and the backup works ---
AuthenticationError = type("AuthenticationError", (Exception,), {})
for error, reason in ((RuntimeError("SECRET detail"), "crashed (RuntimeError)"),
                      (AuthenticationError("invalid x-api-key"), "API key does not work"),
                      (type("BadRequestError", (Exception,), {})("Your credit balance is too low"), "credit is used up")):
    with fresh():
        ok, out = run(D, "05:17", ai=error)
        assert not ok and reason in last()["problem"] and "SECRET" not in json.dumps(last())
        assert last()["result"] == "crashed" and last()["cost"] == 0.2 and not instagram
        ok, _ = run(D, "06:47")
        assert ok and len(instagram) == 1 and last()["costs"] == {"2027-01": 0.4}, "both runs are counted"
for killed in ("create", "publish"):            # died without saving a result, before or during the wait
    with fresh():
        run(D, "05:17", stop_before=killed)
        ok, _ = run(D, "06:47")
        assert ok and len(instagram) == 1 and world.get("writes", 0) == (1 if killed == "create" else 0)

# --- publishing failed: the backup publishes the same post, but looks on Instagram first ---
for failure in ("down", "posted, but error"):
    with fresh():
        ok, out = run(D, "05:17", instagram=failure)
        assert not ok and last()["result"] == "publish failed" and "publishing to Instagram failed" in out
        ok, _ = run(D, "06:47")
        assert ok and instagram == [f"Topic {D}"] and not world.get("writes"), "the same post, exactly once"
        assert last()["result"] == "published" and last()["costs"] == {"2027-01": 0.2} and bot.posted(D)

# --- Meta's error is in the record and in the alert, and a temporary one does not cost the day ---
def meta(temporary):
    return api.InstagramError("POST ID/media", "Fatal: Create media fail", 400, -1, 2207032, temporary)


with fresh():
    ok, out = run(D, "06:00", errors=[meta(True), meta(True)])
    assert ok and len(instagram) == 1 and slept == [0, 30, 90] and out.count("::warning::Try") == 2 and "::error::" not in out
    assert last()["result"] == "published" and last()["instagram_error"] is None and last()["problem"] is None
for temporary, tries in ((True, 5), (False, 1)):
    with fresh():
        ok, out = run(D, "06:00", errors=[meta(temporary) for _ in range(9)])
        assert not ok and len(world["errors"]) == 9 - tries and not instagram and last()["result"] == "publish failed"
        assert last()["instagram_error"] == {"call": "POST ID/media", "status": 400, "code": -1, "subcode": 2207032,
                                             "message": "Fatal: Create media fail", "temporary": temporary, "tries": tries}
        assert f"::error::publishing to Instagram failed after {tries} tr" in out
        assert "(HTTP 400, code -1, subcode 2207032): Fatal: Create media fail" in out
        ok, _ = run(D, "06:47")
        assert ok and len(instagram) == 1 and not world.get("writes") and last()["instagram_error"] is None

# --- monthly limit ---
with fresh():
    ok, _ = run(D, "05:17", cost=11.51)
    ok, out = run(D2, "05:17")
    assert not ok and "monthly limit is reached" in out and not world.get("writes") and len(instagram) == 1
    assert last()["result"] == "monthly limit"
    ok, _ = run(D2, "06:47")
    assert ok and not world.get("writes")
    ok, out = run(D2, "09:00", trigger="workflow_dispatch", live=False)
    assert "monthly limit is reached" in out and not world.get("writes"), "previews stop too"
    ok, _ = run("2027-02-01", "05:17")
    assert ok and len(instagram) == 2 and last()["costs"] == {"2027-01": 11.51, "2027-02": 0.2}
with fresh():
    ok, _ = run(D, "05:17", cost=11.50)
    ok, _ = run(D2, "05:17")
    assert ok and len(instagram) == 2, "exactly enough for one more run"

# --- paused, and paused during the wait ---
with fresh(paused=True):
    ok, out = run(D, "05:17")
    assert ok and "Paused" in out and not (bot.ROOT / "posts" / "last-run.json").exists() and not world.get("writes")
    run(D, "05:17", trigger="workflow_dispatch")
    assert not instagram
with fresh():
    original, bot.wait = bot.wait, lambda: bot.CFG.update(paused=True)      # the owner pauses at 05:40
    run(D, "05:17")
    bot.wait = original
    assert not instagram and bot.FILE.exists() and not bot.posted(D)

# --- previews change nothing ---
with fresh():
    run(D, "20:00", trigger="workflow_dispatch", live=False)
    assert not instagram and not (bot.ROOT / "posts" / "last-run.json").exists()

# --- a Pixabay key that stopped working: the post goes out, and the owner hears of it ---
photos.find, post = real_find, {"photo_searches": ["phone"], "cover_title": "T", "topic": "T"}
broken = N(status_code=400, text="[ERROR 400] Invalid or missing API key", raise_for_status=lambda: 1 / 0)
photos.requests = N(get=lambda *a, **k: broken)
os.environ["PIXABAY_API_KEY"] = "SECRET"
original = write_news
writer.write_news = lambda *a: {**original(*a), **{"photo_searches": ["phone"]}}
with fresh():
    ok, out = run(D, "05:17")
    assert not ok and len(instagram) == 1 and last()["result"] == "published"
    assert last()["problem"] == "the Pixabay API key does not work" and "SECRET" not in out

print("ALL SCHEDULE TESTS PASSED")
