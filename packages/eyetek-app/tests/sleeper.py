"""A child for the tests: runs until interrupted, and says how it ended."""

import sys
import time


def main():
    print("ready", sys.argv[1:], flush=True)
    try:
        while True:
            time.sleep(0.1)
    except KeyboardInterrupt:
        print("interrupted", flush=True)
        time.sleep(0.5)  # cleaning up: another interrupt mustn't cut it
        print("cleaned up", flush=True)
        return 7


def crash():
    return 3


def done():
    return 0
