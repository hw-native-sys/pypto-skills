#!/bin/sh
# Keep existing shell invocations working with the same Python build limiter.
exec python "$(dirname "$0")/limited_build.py" "$@"
