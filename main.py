"""Undervisited Radar: kind-conditional ranker.

The whole platform drifts from week to week, so the signal that separates a
breakout from the field changes with the week's kind.  This entry first reads
the week's kind off the established games, then ranks the eligible games with a
kind-specific rule: growth-first in a drifting-down week, an even blend in a
flat week, level-first in a drifting-up week, and no picks at all in a week
too weak to produce a breakout.
"""

import json
import math
import os
import sys


# ---------------------------------------------------------------- statistics

def log_slope(values):
    """Least-squares slope of log(value + 5) over the series."""
    n = len(values)
    if n < 2:
        return 0.0
    mean_x = (n - 1) / 2.0
    logs = [math.log(v + 5.0) for v in values]
    mean_y = sum(logs) / n
    num = sum((i - mean_x) * (y - mean_y) for i, y in enumerate(logs))
    den = sum((i - mean_x) ** 2 for i in range(n))
    return num / den if den else 0.0


def median(values):
    ordered = sorted(values)
    n = len(ordered)
    if not n:
        return 0.0
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def established_drift(games):
    """Median 7-day growth of the games too big to be eligible."""
    slopes = []
    for game in games:
        if game["visits"] < 25000:
            continue
        slopes.append(log_slope(game["daily_visits"][-7:]))
    return median(slopes), slopes


# ------------------------------------------------------------ per-game reads

def read_game(game):
    """Return the game's sustained level, its excess growth and its engagement."""
    daily = [float(v) for v in game["daily_visits"]]
    active = sum(1 for v in daily if v > 0.0)

    if active < 9:
        # A launch: only the days since release say anything.  Its ramp is
        # capped so that starting from a tiny base does not read as momentum.
        seen = daily[-active:] if active else [0.0]
        recent = seen[-3:]
        level = max(1.0, sum(recent) / len(recent))
        growth = min(0.15, log_slope(seen))
    else:
        # Cap a one-day promo spike, then take the level from the last 5 days.
        window = daily[-7:]
        cap = 2.5 * max(1.0, median(window))
        cleaned = list(daily)
        for i in range(max(0, len(cleaned) - 3), len(cleaned)):
            if cleaned[i] > cap:
                cleaned[i] = median(window)
        level = max(1.0, median(cleaned[-5:]))
        growth = log_slope(cleaned[-7:])

    spike = max(daily[-6:]) > 2.5 * max(1.0, median(daily[-7:]))

    return {
        "id": game["id"],
        "level": level,
        "growth": growth,
        "active": active,
        "spike": spike,
        "session": float(game.get("avg_session_min") or 0.0),
    }


def week_kind(games):
    """Classify the week from how the established games drifted.

    Returns one of "none", "quiet", "normal", "viral" together with the drift
    the ranking uses as its ambient baseline.
    """
    drift, slopes = established_drift(games)
    if not slopes:
        return "normal", drift
    rising = sum(1 for s in slopes if s > 0.0) / float(len(slopes))

    # A week too weak to break anything out: the platform shrank and hardly any
    # established game grew.  An empty list is the only answer that scores.
    if drift < -0.0185 or rising < 0.325:
        return "none", drift
    # Drifting down: only a game growing against the tide is worth a pick.
    if drift < -0.0018 or rising < 0.47:
        return "quiet", drift
    # Drifting up: the hot platform lifts fast growth everywhere, so the
    # separating signal moves to the level the game already holds.
    if drift > 0.014 or rising > 0.62:
        return "viral", drift
    return "normal", drift


RULES = {
    # kind: (growth weight, picks)
    "quiet": (16.0, 3),
    "normal": (10.0, 7),
    "viral": (6.0, 10),
}


def rank(games):
    eligible = [g for g in games if g["visits"] < 25000]
    if not eligible:
        return []

    kind, drift = week_kind(games)
    if kind == "none":
        return []

    weight, picks = RULES[kind]
    rows = [read_game(g) for g in eligible]

    # Games with one day of history or a fresh one-day spike cannot be read
    # reliably; keep them out unless the pool would get too thin.
    pool = [r for r in rows if r["active"] >= 2 and not r["spike"]]
    if len(pool) < picks:
        pool = rows

    if kind == "quiet":
        # The brief's quiet rule also asks for a level above the cohort's
        # median, and for growth that actually beats the drift.
        bar = median([r["level"] for r in pool])
        strong = [r for r in pool if r["level"] >= bar and r["growth"] - drift > 0.02]
        if len(strong) >= 1:
            pool = strong

    def score(row):
        excess = row["growth"] - drift
        return (math.log(row["level"])
                + weight * excess
                + 1.2 * math.log1p(row["session"] / 10.0))

    ordered = sorted(pool, key=lambda r: (-score(r), r["id"]))
    return [r["id"] for r in ordered[:picks]]


# --------------------------------------------------------------------- main

def write_answer(output_dir, case_id, ids):
    if not os.path.isdir(output_dir):
        os.makedirs(output_dir)
    path = os.path.join(output_dir, case_id + ".out")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"ranked": ids}) + "\n")


def main(argv):
    # In the grader /input and /output are the mounts; a sandbox that stands the
    # mounts in with host directories names them in the environment instead.
    input_dir = argv[1] if len(argv) > 1 else os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    output_dir = argv[2] if len(argv) > 2 else os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")

    names = sorted(name for name in os.listdir(input_dir) if name.endswith(".in"))
    if not names:
        return 0

    for name in names:
        case_id = name[:-3]
        with open(os.path.join(input_dir, name), encoding="utf-8") as handle:
            snapshot = json.load(handle)
        write_answer(output_dir, case_id, rank(snapshot["games"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
