import json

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


if __name__ == "__main__":
    test_summarize()
    print("ok")
