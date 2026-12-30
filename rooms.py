#!/usr/bin/env python3
"""Create BBB rooms and fill them with bots, a few rooms at a time.

One bot container per room. Rooms of the same step join in turns, so one
participant enters every --interval seconds (round robin over the rooms).
During each hold the server is asked how many of this machine's bots still have
audio and video; more than --max-failed percent missing at the end stops the run.
Reads BBB_URL and BBB_SECRET from .env. Ctrl-C (SIGINT) or SIGTERM stops all
bots and ends rooms.

One room filled from several machines: give all the same --share, and add
--no-end on all but one. The machine without --no-end owns the room: it brings
the moderator, ends the room, and needs the longer --hold.

  ./rooms.py --rooms 16 --step 2 --hold 300     # capacity ramp
  ./rooms.py --rooms 10 --step 10 --hold 900    # all rooms at once, then hold
  ./rooms.py --rooms 4 --audio 0 --video 0 --both 0 --idle 15   # no media
"""
import argparse
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))


def load_env(path):
    with open(path) as f:
        pairs = (l.strip().split("=", 1) for l in f if "=" in l and not l.lstrip().startswith("#"))
        return {k.strip(): v.strip().strip("\"'") for k, v in pairs}


def api(env, call, **params):
    base = env["BBB_URL"].rstrip("/")
    for suffix in ("/api", "/bigbluebutton"):
        base = base[: -len(suffix)] if base.endswith(suffix) else base
    query = urllib.parse.urlencode(params)
    checksum = hashlib.sha1((call + query + env["BBB_SECRET"]).encode()).hexdigest()
    url = f"{base}/bigbluebutton/api/{call}?{query}&checksum={checksum}"
    with urllib.request.urlopen(url, timeout=30) as r:
        body = r.read().decode()
    if "<returncode>SUCCESS</returncode>" not in body:
        raise RuntimeError(f"{call} failed: {body[:300]}")
    return body


def summarize(lines, expected):
    """Count one room's report. Returns (ok, failed, finished_joining)."""
    ready, bad, finished = set(), set(), False
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue  # half-written last line
        event, user = e.get("event"), e.get("username")
        if event == "client_ready":
            ready.add(user)
        elif event == "client_failed" or (
            event in ("audio_connected", "webcam_started") and e.get("success") is False
        ):
            bad.add(user)
        elif event == "run_clients_processed":
            finished = True
    ok = len(ready - bad)
    failed = expected - ok if finished else len(bad)
    return ok, failed, finished


def read_report(name, expected):
    path = os.path.join(HERE, "reports", f"{name}.jsonl")
    if not os.path.exists(path):
        return 0, 0, False
    with open(path) as f:
        return summarize(f, expected)


def room_user_ids(name):
    """userIDs of this machine's bots in one room, from its report."""
    ids = set()
    path = os.path.join(HERE, "reports", f"{name}.jsonl")
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("event") == "client_started":
                    ids.add(e.get("userID"))
    return ids


def media_counts(xml, ids):
    """(with audio, with video) among the given users in a getMeetingInfo reply."""
    audio = video = 0
    for a in ET.fromstring(xml).iter("attendee"):
        if a.findtext("userID") in ids:
            audio += "true" in (a.findtext("hasJoinedVoice"), a.findtext("isListeningOnly"))
            video += a.findtext("hasVideo") == "true"
    return audio, video


def running(name):
    out = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", name], capture_output=True, text=True
    )
    return out.stdout.strip() == "true"


def handle_signals(handler=signal.default_int_handler):
    """Raise KeyboardInterrupt on SIGINT and SIGTERM, so cleanup runs.

    A background job starts with SIGINT ignored, so set it explicitly.
    """
    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)


def start_bot(args, name, period_ms):
    # A shared room name repeats between runs: drop the previous report.
    report = os.path.join(HERE, "reports", f"{name}.jsonl")
    if os.path.exists(report):
        os.remove(report)
    subprocess.run(
        ["docker", "compose", "run", "-d", "--name", name,
         "-e", f"BBB_BOT_JOIN_PERIOD_MS={period_ms}",
         "-e", f"BBB_BOT_REPORT_FILE={name}.jsonl",
         # A moderator sees every webcam, so a shared room gets only one.
         *(["-e", "BBB_BOT_FIRST_CLIENT_AS_MODERATOR=false"] if args.no_end else []),
         "app", "./cli.js", "stress", name.removesuffix(args.tag),
         "-w", str(args.both), "-m", str(args.audio), "-V", str(args.video), "-l", str(args.listen),
         "-i", str(args.idle), "-d", "86400"],
        cwd=HERE, check=True, stdout=subprocess.DEVNULL,
        env={**os.environ, "DOCKER_USER": f"{os.getuid()}:{os.getgid()}"},
    )


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--rooms", type=int, required=True, help="total rooms on this bot machine")
    p.add_argument("--step", type=int, default=2, help="rooms added per step")
    p.add_argument("--hold", type=int, default=300, help="seconds to hold after each step")
    p.add_argument("--audio", type=int, default=5, help="audio-only participants per room")
    p.add_argument("--video", type=int, default=5, help="video-only participants per room")
    p.add_argument("--both", type=int, default=5, help="audio+video participants per room")
    p.add_argument("--listen", type=int, default=0, help="listen-only participants per room")
    p.add_argument("--idle", type=int, default=0, help="participants without audio or video per room")
    p.add_argument("--interval", type=float, default=3, help="seconds between joins")
    p.add_argument("--max-failed", type=float, default=5, help="stop above this percent of failed bots")
    p.add_argument("--prefix", default="load", help="room prefix, unique per bot machine")
    p.add_argument("--share", help="room name base, same on every machine that fills these rooms")
    p.add_argument("--tag", default="", help="container name suffix, to fill one shared room twice from this machine")
    p.add_argument("--no-end", action="store_true", help="another machine owns the rooms: bring no moderator, leave them open on exit")
    args = p.parse_args()
    handle_signals()

    env = load_env(os.path.join(HERE, ".env"))
    per_room = args.audio + args.video + args.both + args.listen + args.idle
    run = args.share or f"{args.prefix}-{time.strftime('%m%d-%H%M%S')}"
    rooms = []
    for d in ("reports", "screenshots"):
        os.makedirs(os.path.join(HERE, d), exist_ok=True)

    def totals():
        results = [read_report(n, per_room) for n in rooms]
        return sum(r[0] for r in results), sum(r[1] for r in results)

    def log(message):
        print(f"{time.strftime('%H:%M:%S')} {message}", flush=True)

    def media():
        """Log active audio and video. Returns False when too much is missing."""
        audio = video = 0
        for n in rooms:
            try:
                a, v = media_counts(api(env, "getMeetingInfo", meetingID=n.removesuffix(args.tag)), room_user_ids(n))
            except Exception as e:  # server busy or room gone: counts as missing
                log(f"getMeetingInfo {n} failed: {str(e)[:100]}")
                continue
            audio, video = audio + a, video + v
        want_audio = len(rooms) * (per_room - args.idle)
        want_video = len(rooms) * (args.video + args.both)
        log(f"media: audio {audio}/{want_audio}, video {video}/{want_video}")
        return all((want - got) * 100 <= args.max_failed * want
                   for got, want in ((audio, want_audio), (video, want_video)))

    try:
        for first in range(0, args.rooms, args.step):
            batch = [f"{run}-{i + 1:03d}{args.tag}" for i in range(first, min(first + args.step, args.rooms))]
            period_ms = int(args.interval * len(batch) * 1000)
            log(f"adding {len(batch)} rooms, total {len(rooms) + len(batch)} "
                f"({(len(rooms) + len(batch)) * per_room} participants)")
            for name in batch:
                meeting = name.removesuffix(args.tag)
                api(env, "create", meetingID=meeting, name=meeting, record="false",
                    attendeePW="ap", moderatorPW="mp")
                rooms.append(name)
                start_bot(args, name, period_ms)
                time.sleep(args.interval)

            deadline = time.time() + per_room * max(period_ms / 1000, 120) + 180
            while time.time() < deadline:
                if all(read_report(n, per_room)[2] or not running(n) for n in batch):
                    break
                time.sleep(10)

            ok, failed = totals()
            missing = len(rooms) * per_room - ok
            log(f"joined ok {ok}, failed {failed}, not ready {missing}")
            if missing * 100 > args.max_failed * len(rooms) * per_room:
                log("STOP: too many failed bots")
                return 1

            log(f"full. holding {args.hold}s. Check node and bot CPU/RAM now.")
            end = time.time() + args.hold
            healthy = media()
            while time.time() < end:
                time.sleep(max(0, min(30, end - time.time())))
                healthy = media()
            dead = [n for n in rooms if not running(n)]
            ok, failed = totals()
            log(f"after hold: ok {ok}, failed {failed}, dead containers {len(dead)}")
            if dead:
                log("STOP: bot containers died")
                return 1
            if not healthy:
                log("STOP: too much audio or video lost")
                return 1
        log("done")
        return 0
    except KeyboardInterrupt:
        log("interrupted")
        return 130
    finally:
        handle_signals(signal.SIG_IGN)  # a second signal must not stop cleanup
        log("cleaning up")
        for name in rooms:
            with open(os.path.join(HERE, "reports", f"{name}.log"), "w") as out:
                subprocess.run(["docker", "logs", name], stdout=out, stderr=subprocess.STDOUT)
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
            if args.no_end:
                continue
            try:
                api(env, "end", meetingID=name.removesuffix(args.tag), password="mp")
            except Exception:
                pass  # room never started or already ended


if __name__ == "__main__":
    sys.exit(main())
