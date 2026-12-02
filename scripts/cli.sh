#!/bin/sh
# The old command-line version (Mac/Linux). In this folder run:  sh cli.sh
cd "$(dirname "$0")"
PYTHONPATH="$(cd .. && pwd)" python3 -m pivot_app.cli "$@"
