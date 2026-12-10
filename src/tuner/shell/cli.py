import sys

from tuner.core.usage import usage


def main() -> int:
    _ = sys.stderr.write(f"{usage()}\n")
    return 2
