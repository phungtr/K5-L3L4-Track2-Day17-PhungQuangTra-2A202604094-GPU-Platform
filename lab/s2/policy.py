"""Section 2 · autoscaling policies.  YOU EDIT THIS FILE (policy_queue).

A policy is called every DECIDE_EVERY seconds with an observation and a dict it may use
as memory. It returns the number of workers it wants (the controller clamps to [MIN, MAX]).

    Obs fields:
      t            seconds since start
      waiting      tasks in the queue, not started
      running      tasks being served right now
      ready        workers that finished cold start and take work
      starting     workers still in cold start (they cost money, serve nothing)
      cpu          mean CPU utilisation of ready workers, 0..1
      cold_s       cold start of one worker, seconds (from your Section 1 result)
      capacity     tasks/s one ready worker can serve
"""
from __future__ import annotations

import math
from dataclasses import dataclass

MIN_WORKERS, MAX_WORKERS = 1, 16
DECIDE_EVERY = 5


@dataclass
class Obs:
    t: float
    waiting: int
    running: int
    ready: int
    starting: int
    cpu: float
    cold_s: float
    capacity: float


def policy_cpu(obs: Obs, mem: dict) -> int:
    """Baseline, shaped like the Kubernetes HPA: desired = ceil(current * metric / target),
    tolerance 10 %, scale-down only after the recommendation has stayed lower for 30 s."""
    target, tol, window = 0.60, 0.10, 30
    current = obs.ready + obs.starting
    ratio = obs.cpu / target
    desired = current if abs(ratio - 1) <= tol else math.ceil(current * ratio)
    hist = mem.setdefault("recs", [])
    hist.append((obs.t, desired))
    mem["recs"] = hist = [(t, d) for t, d in hist if obs.t - t <= window]
    if desired < current:
        desired = max(d for _, d in hist)
    return desired


QUEUE_TARGET_UTIL = 0.7          # ρ: run ready workers at ~70 % so noise does not build a queue
QUEUE_DRAIN_S = DECIDE_EVERY     # clear the backlog within one decision interval
QUEUE_HOLD_DOWN_S = 2 * DECIDE_EVERY   # demand must stay low this long before scaling down


def policy_queue(obs: Obs, mem: dict) -> int:
    """Scale on the work that is waiting, not on CPU.

    1. Arrival rate λ ≈ tasks served this second + how fast the queue grew since the last
       decision (served alone saturates at ready·capacity and hides the real demand).
    2. Backlog when new workers become Ready = what waits now + what piles up during one
       cold start, max(0, λ − ready·capacity)·cold_s. Workers still starting are not counted
       as capacity here (they serve nothing yet).
    3. want = λ/(capacity·ρ) + backlog/(capacity·drain). The controller compares this with
       ready + starting, so workers already starting are counted exactly once.
    4. Scale down only when the queue is empty and the lower target has held for
       QUEUE_HOLD_DOWN_S, so a short dip does not make us pay the cold start again.
    """
    cap = max(obs.capacity, 1e-9)
    current = obs.ready + obs.starting

    if "t" in mem:
        dt = max(1.0, obs.t - mem["t"])
        lam = max(0.0, obs.running + (obs.waiting - mem["waiting"]) / dt)
    else:
        lam = float(obs.running)
    mem["t"], mem["waiting"] = obs.t, obs.waiting

    backlog = obs.waiting + max(0.0, lam - obs.ready * cap) * obs.cold_s
    need = lam / (cap * QUEUE_TARGET_UTIL) + backlog / (cap * QUEUE_DRAIN_S)
    want = max(MIN_WORKERS, math.ceil(need))

    if want >= current or obs.waiting > 0:
        mem["low_since"] = None
        return max(want, current)
    if mem.get("low_since") is None:
        mem["low_since"] = obs.t
    return want if obs.t - mem["low_since"] >= QUEUE_HOLD_DOWN_S else current


POLICIES = {"cpu": policy_cpu, "queue": policy_queue}
