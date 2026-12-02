"""Run any skill script with Windows' certificate store trusted.

Fixes CERTIFICATE_VERIFY_FAILED caused by antivirus HTTPS scanning.
Usage: python tools/run.py <script.py> [args...]
"""
import runpy
import sys

import truststore

truststore.inject_into_ssl()

script = sys.argv[1]
sys.argv = sys.argv[1:]
runpy.run_path(script, run_name="__main__")
