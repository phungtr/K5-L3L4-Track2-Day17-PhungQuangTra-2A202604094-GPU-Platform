"""Section 2 · ways to run N tasks.  YOU EDIT THIS FILE.

Every runner takes the same arguments and returns the list of results in task order:
    run_xxx(fn, tasks, n) -> list
where `tasks` is a list of tuples of ints and `fn(*task)` does one unit of work.

Status:
    run_sequential   given
    run_threads      given
    run_processes    fixed: a lambda cannot be pickled, so under `spawn` the child never
                     received the work. The pool now gets a module-level helper plus the
                     (picklable, module-level) workload function and the task tuple.
    run_async        written: a Semaphore caps work in flight at n, gather keeps order.
"""
from __future__ import annotations

import asyncio
import multiprocessing as mp
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor


def _call(fn, task):
    """Top-level so it pickles by name; the child imports this module and finds it."""
    return fn(*task)


def run_sequential(fn, tasks, n=1):
    return [fn(*t) for t in tasks]


def run_threads(fn, tasks, n):
    with ThreadPoolExecutor(max_workers=n) as ex:
        return list(ex.map(lambda t: fn(*t), tasks))


def run_processes(fn, tasks, n):
    tasks = list(tasks)
    with ProcessPoolExecutor(max_workers=n, mp_context=mp.get_context("spawn")) as ex:
        # Executor.map yields results in submission order, whatever order they finish in.
        return list(ex.map(_call, [fn] * len(tasks), tasks))


async def run_async(afn, tasks, n):
    """Run `afn(*task)` coroutines with at most n in flight. Return results in task order."""
    sem = asyncio.Semaphore(n)

    async def one(task):
        async with sem:
            return await afn(*task)

    # gather returns results in the order of its arguments, not completion order.
    return await asyncio.gather(*(one(t) for t in tasks))


RUNNERS = {"sequential": run_sequential, "threads": run_threads, "processes": run_processes}
