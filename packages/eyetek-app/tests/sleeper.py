"""A child for the tests: runs until interrupted, and says how it ended."""

import sys
import time


def main():
    try:
        # Ready once an interrupt is caught: the tests interrupt it as soon
        # as they read this, which on a slow machine can be before a line
        # outside the try would have run
        print("ready", sys.argv[1:], flush=True)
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
