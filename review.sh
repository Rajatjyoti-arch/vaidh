#!/bin/sh
# The same as: python3 start.py review
exec python3 "$(dirname "$0")/start.py" review
