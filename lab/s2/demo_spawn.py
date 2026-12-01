"""Run me:  python run.py s2 spawn      (or: python -m lab.s2.demo_spawn)

Works on some Linux setups, breaks on Windows/macOS. Read the error, then fix THIS file
so it works everywhere. Do not change the start method.

Why it broke: under `spawn` every child starts a fresh interpreter and re-imports this
module. Without the `__main__` guard each child ran the pool-creating code again at import
time, so Python stops it ("An attempt has been made to start a new process before the
current process has finished its bootstrapping phase"). The fix keeps only definitions at
module level (so children can import `square` by name) and runs the pool under the guard.
"""
import multiprocessing as mp
import os
from concurrent.futures import ProcessPoolExecutor


def square(x):
    return x * x


def main():
    print(f"pid {os.getpid()} starting a pool")
    with ProcessPoolExecutor(2, mp_context=mp.get_context("spawn")) as pool:
        print(list(pool.map(square, range(8))))


if __name__ == "__main__":
    mp.set_start_method("spawn", force=True)
    main()
