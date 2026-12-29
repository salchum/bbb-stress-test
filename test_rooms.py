import json
import os
import signal
import sys
import tempfile

import rooms
from rooms import summarize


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


def run_main(*argv):
    """Run main() with no Docker or BBB. Returns the API calls made."""
    calls = []
    with tempfile.TemporaryDirectory() as tmp:
        fake = dict(
            HERE=tmp,
            load_env=lambda path: {},
            api=lambda env, call, **p: calls.append((call, p["meetingID"])),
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
            sys.argv = ["rooms.py", "--rooms", "1", "--step", "1", "--hold", "0", *argv]
            assert rooms.main() == 0
        finally:
            vars(rooms).update(real)
            rooms.time.sleep, rooms.subprocess.run, sys.argv = sleep, run, old_argv
            rooms.handle_signals()
    return calls


def test_shared_room():
    assert run_main("--share", "t3") == [("create", "t3-001"), ("end", "t3-001")]
    assert run_main("--share", "t3", "--no-end") == [("create", "t3-001")]


if __name__ == "__main__":
    test_summarize()
    test_signal_after_background_ignore()
    test_shared_room()
    print("ok")
