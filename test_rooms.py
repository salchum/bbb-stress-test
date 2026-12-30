import json
import os
import signal
import sys
import tempfile

import groups
import rooms
from rooms import media_counts, summarize


def lines(*events):
    return [json.dumps(dict(event=e, username=u, **kw)) for e, u, kw in events]


def test_summarize():
    report = lines(
        ("client_ready", "a", {}),
        ("webcam_started", "b", {"success": False}),
        ("client_ready", "b", {}),
        ("client_failed", "c", {}),
    )
    assert summarize(report, 4) == (1, 2, False)
    done = report + lines(("run_clients_processed", None, {})) + ['{"half']
    assert summarize(done, 4) == (1, 3, True)


def meeting_info(*attendees):
    """getMeetingInfo reply for (userID, voice, listen_only, video) tuples."""
    return "<response><attendees>" + "".join(
        f"<attendee><userID>{u}</userID><hasJoinedVoice>{str(j).lower()}</hasJoinedVoice>"
        f"<isListeningOnly>{str(l).lower()}</isListeningOnly><hasVideo>{str(v).lower()}</hasVideo></attendee>"
        for u, j, l, v in attendees
    ) + "</attendees></response>"


def test_media_counts():
    xml = meeting_info(("a", True, False, True), ("b", False, True, False),
                       ("c", False, False, True), ("human", True, False, True))
    assert media_counts(xml, {"a", "b", "c"}) == (2, 2)


def test_signal_after_background_ignore():
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # like a background job
        rooms.handle_signals()
        try:
            os.kill(os.getpid(), sig)
            signal.sigtimedwait([], 0.1)
        except KeyboardInterrupt:
            continue
        raise AssertionError(f"signal {sig} ignored")


def run_main(*argv, webcam=True, code=0):
    """Run main() with no Docker or BBB. Returns the calls that change rooms."""
    calls = []

    def api(env, call, **p):
        if call == "getMeetingInfo":
            return meeting_info(("bot", True, False, webcam))
        calls.append((call, p["meetingID"]))

    with tempfile.TemporaryDirectory() as tmp:
        fake = dict(
            HERE=tmp,
            load_env=lambda path: {},
            api=api,
            room_user_ids=lambda name: {"bot"},
            start_bot=lambda args, name, period_ms: None,
            read_report=lambda name, expected: (expected, 0, True),
            running=lambda name: True,
        )
        real = {k: getattr(rooms, k) for k in fake}
        sleep, run, old_argv = rooms.time.sleep, rooms.subprocess.run, sys.argv
        try:
            vars(rooms).update(fake)
            rooms.time.sleep = lambda s: None
            rooms.subprocess.run = lambda *a, **k: None
            sys.argv = ["rooms.py", "--rooms", "1", "--step", "1", "--hold", "0",
                        "--audio", "0", "--video", "0", "--both", "1", *argv]
            assert rooms.main() == code
        finally:
            vars(rooms).update(real)
            rooms.time.sleep, rooms.subprocess.run, sys.argv = sleep, run, old_argv
            rooms.handle_signals()
    return calls


def test_lost_webcam_stops_the_run():
    run_main(webcam=False, code=1)
    run_main("--max-failed", "100", webcam=False)


def test_shared_room():
    assert run_main("--share", "t3") == [("create", "t3-001"), ("end", "t3-001")]
    assert run_main("--share", "t3", "--no-end") == [("create", "t3-001")]
    assert run_main("--share", "t3", "--tag=-b1") == [("create", "t3-001"), ("end", "t3-001")]


def test_groups():
    machines, room_ids = range(1, 11), range(1, 6)
    for active in groups.LEVELS:
        for room in room_ids:
            placed = [groups.role(bot, room, active) for bot in machines]
            assert sum(kind == "both" for kind, _ in placed) * groups.SIZE == active / 2
            assert [kind for kind, owner in placed if owner] == ["both"]
        # No machine carries more than 15 webcams.
        assert all(sum(groups.role(bot, room, active)[0] == "both" for room in room_ids) in (2, 3) for bot in machines)
    for low, high in ((40, 50), (50, 60)):
        for room in room_ids:
            assert sum(groups.role(bot, room, low) != groups.role(bot, room, high) for bot in machines) == 1


if __name__ == "__main__":
    test_groups()
    test_summarize()
    test_media_counts()
    test_lost_webcam_stops_the_run()
    test_signal_after_background_ignore()
    test_shared_room()
    print("ok")
