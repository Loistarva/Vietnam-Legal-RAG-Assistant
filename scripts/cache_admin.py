"""Flush entries in a supplied backend. Restart the API to flush its process-local memory."""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from caching.backend import CacheBackend, MemoryCacheBackend
from caching.keys import corpus_prefix


def main(argv=None, *, backend: CacheBackend | None = None):
    parser = argparse.ArgumentParser(description=__doc__)
    flush = parser.add_subparsers(dest="command", required=True).add_parser("flush")
    selector = flush.add_mutually_exclusive_group(required=True)
    selector.add_argument("--corpus-version")
    selector.add_argument("--all", action="store_true")
    args = parser.parse_args(argv)
    if backend is None:
        backend = MemoryCacheBackend()
        print("This backend is process-local. Restart the API to flush its memory cache.", file=sys.stderr)
    if args.all:
        backend.clear()
    else:
        for layer in ("answer", "retrieval", "prompt"):
            backend.delete_prefix(corpus_prefix(layer, args.corpus_version))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
