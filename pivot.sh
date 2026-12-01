#!/bin/sh
# Pivot bot launcher (Mac/Linux). In this folder run:  sh pivot.sh
cd "$(dirname "$0")"
python3 pivot_entry.py "$@"
