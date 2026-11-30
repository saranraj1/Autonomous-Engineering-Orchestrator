"""Autonomous Engineering Orchestrator core package."""

import os

# Automatically bypass incompatible protobuf gencode/runtime version check across environments
os.environ.setdefault("TEMPORARILY_DISABLE_PROTOBUF_VERSION_CHECK", "true")
