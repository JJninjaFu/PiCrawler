"""Our own tricks and dances (src/picrawler_app/moves.py) on the phone remote.

Kept out of controller.py on purpose: the controller only lists the buttons
and calls ``play`` from its robot thread. Servo writes go through the
controller's own ``_write`` (50 Hz, rate limited, calibration applied), the
same path the smooth gait uses.
"""

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from picrawler_app.gait import Gait  # noqa: E402
from picrawler_app.moves import MOVES, TEMPO_MAX, Move, leg_coords  # noqa: E402

PREFIX = "trick: "
TEMPO_MIN = 0.5

# Extra phone buttons, in the same shape as controller.ACTIONS: key -> (label, move)
ACTIONS = {name: (m.label, PREFIX + name) for name, m in MOVES.items()}


def is_trick(move):
    return isinstance(move, str) and move.startswith(PREFIX)


def tempo_for(speed):
    """Speed slider (20..100) -> tempo (0.5 .. 1.2). The default speed 40 gives
    about 0.68, so moves play at roughly two thirds of their designed pace."""
    k = (max(20, min(100, speed)) - 20) / 80
    return TEMPO_MIN + (TEMPO_MAX - TEMPO_MIN) * k


def play(ctl, move, gen, tick=0.02):
    """Play a trick from the controller's robot thread. Returns early on Stop,
    a new trick or a mode change, after settling safely (see ``_settle``)."""
    m = MOVES[move[len(PREFIX):]]
    if not ctl._home_feet(Gait(), gen):
        return
    t, nxt = 0.0, time.monotonic()
    while t < m.duration:
        if ctl._stopped(gen):
            _settle(ctl, m.pose(t), tick)
            return
        t = min(m.duration, t + tick * tempo_for(ctl.speed))
        ctl._write(leg_coords(*m.pose(t)), tick)
        nxt += tick
        time.sleep(max(0.0, nxt - time.monotonic()))
        if time.monotonic() - nxt > 0.2:     # fell behind: don't rush to catch up
            nxt = time.monotonic()


def settle_move(pose):
    """From a pose part way through a move: any lifted foot goes back down on
    its spot while the body stays leaned away from it, then the body returns
    to the normal stand with every foot on the ground."""
    body, feet = pose
    s = Move("settle", "Settle", [(0.0, tuple(body), tuple(tuple(p) for p in feet), "smooth")])
    s.to(0.6, feet={i: (0, 0, 0) for i in range(4)})
    return s.home(0.9)


def _settle(ctl, pose, tick):
    s = settle_move(pose)
    t = 0.0
    while t < s.duration:
        t = min(s.duration, t + tick)
        ctl._write(leg_coords(*s.pose(t)), tick)
        time.sleep(tick)
