"""CareOps Copilot evaluation harness."""

import os

# Evals data stays local: no product telemetry from DeepEval.
os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "1")
