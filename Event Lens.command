#!/bin/sh
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
if [ ! -x .runtime/app/bin/python ]; then sh install.sh; fi
exec .runtime/app/bin/python -m eventlens desktop
