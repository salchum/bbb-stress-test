#!/usr/bin/env python3
"""Fill shared 50-participant rooms from 10 bot machines, 5 bots per room each.

Run the same command on every machine, only --bot differs. A strong machine can
stand in for a weak one by taking its number too. A group of 5 is either
"both" (microphone and webcam) or "listen" (listen-only). Going from 40 to 60
percent swaps one group per room and step; the other participants stay.
Run it again with other values to change the load, and with --rooms 0 to stop.

  ./groups.py --bot 1 --rooms 5 --active 40
  ./groups.py --bot 6 1 --rooms 5 --active 40    # machine 6 also does the work of 1
"""
import argparse
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
MACHINES, SIZE = 10, 5
LEVELS = (40, 50, 60)


def role(bot, room, active):
    """(kind, owner) of the group that machine `bot` (1-10) brings to `room` (1-5)."""
    position = (bot + 2 * room) % MACHINES
    return ("both" if position * 10 < active else "listen"), position == 0


def command(bot, room, kind, owner):
    both, listen = (SIZE, 0) if kind == "both" else (0, SIZE)
    return ["/usr/bin/python3", "rooms.py", "--share", f"room{room}", f"--tag=-b{bot}", "--rooms", "1", "--step", "1",
            "--audio", "0", "--video", "0", "--both", str(both), "--listen", str(listen),
            "--hold", "14400", "--max-failed", "100", *([] if owner else ["--no-end"])]


def is_active(unit):
    return subprocess.run(["systemctl", "is-active", "-q", unit]).returncode == 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--bot", type=int, required=True, nargs="+", choices=range(1, MACHINES + 1), help="number of this machine")
    p.add_argument("--rooms", type=int, required=True, choices=range(6), help="rooms open in total, 0 stops all")
    p.add_argument("--active", type=int, default=40, choices=LEVELS, help="percent with microphone and webcam")
    args = p.parse_args()

    wanted = {}
    for bot in args.bot:
        for room in range(1, args.rooms + 1):
            kind, owner = role(bot, room, args.active)
            wanted[f"room{room}-b{bot}-{kind}"] = command(bot, room, kind, owner)

    # Stop first: both kinds of one room use the same container name.
    units = [f"room{room}-b{bot}-{kind}"
             for bot in range(1, MACHINES + 1) for room in range(1, 6) for kind in ("both", "listen")]
    old = [u for u in units if u not in wanted and is_active(u)]
    if old:
        subprocess.run(["systemctl", "stop", *old], check=True)
    os.makedirs(os.path.join(HERE, "reports"), exist_ok=True)
    for unit, cmd in wanted.items():
        if is_active(unit):
            continue
        log = f"append:{HERE}/reports/{unit}.log"
        subprocess.run(["systemd-run", "-q", "--collect", f"--unit={unit}", f"--working-directory={HERE}",
                        "--setenv=HOME=/root", "-p", f"StandardOutput={log}", "-p", f"StandardError={log}", *cmd],
                       check=True)
    print(f"stopped {old or 'none'}, running {sorted(wanted)}")


if __name__ == "__main__":
    main()
