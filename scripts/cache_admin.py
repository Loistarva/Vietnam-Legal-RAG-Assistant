"""Flush an injected cache backend. Without one, report that the API must restart and exit with code 2."""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from caching.backend import CacheBackend
from caching.keys import corpus_prefix


def main(argv=None, *, backend: CacheBackend | None = None):
    parser = argparse.ArgumentParser(description=__doc__)
    flush = parser.add_subparsers(dest="command", required=True).add_parser("flush")
    selector = flush.add_mutually_exclusive_group(required=True)
    selector.add_argument("--corpus-version")
    selector.add_argument("--all", action="store_true")
    args = parser.parse_args(argv)
    if backend is None:
        print("CLI không thể truy cập bộ nhớ đệm của tiến trình API. Hãy khởi động lại API để xóa bộ nhớ đệm.",
              file=sys.stderr)
        return 2
    if args.all:
        backend.clear()
    else:
        for layer in ("answer", "retrieval", "prompt"):
            backend.delete_prefix(corpus_prefix(layer, args.corpus_version))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
