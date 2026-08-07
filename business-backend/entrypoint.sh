#!/bin/sh
set -eu

# Docker Desktop can stop without giving Rails time to remove this file.
rm -f /app/tmp/pids/server.pid

exec "$@"
