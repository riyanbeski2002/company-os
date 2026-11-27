#!/usr/bin/env python3
"""Stands in for sandbox-exec/bwrap in tests: runs the wrapped command unconfined."""
import os
import sys

os.execvp(sys.argv[1], sys.argv[1:])
