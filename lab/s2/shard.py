"""Section 2 · stage 5b · how parcels are split across worker processes.  YOU EDIT THIS FILE.

Each worker process receives the FULL list of parcel ids and keeps only the ones where
shard_of(shard_key(parcel), n) == its rank. Run `python run.py s2 shard` and read the report:
every parcel must be processed exactly once, and no worker should carry most of the load.

The two problems that were here:
  1. Built-in `hash()` of a str is salted per interpreter (PYTHONHASHSEED), so each spawned
     process computed a different owner for the same key: some parcels were taken by two
     workers, some by none. A content hash (blake2b of the bytes) gives every process the
     same answer.
  2. Keying on the depot alone puts every parcel of a depot on one worker, and depots are
     skewed (HCM is ~45 % of parcels), so one worker carried most of the load. Keying on the
     whole parcel id (depot-route-sequence, unique per parcel) spreads parcels evenly.
"""
from __future__ import annotations

import hashlib


def shard_key(parcel_id: str) -> str:
    # parcel ids look like "HCM-0042-0000137": depot - route - sequence
    return parcel_id


def shard_of(key: str, n: int) -> int:
    digest = hashlib.blake2b(key.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") % n
