import os
import sys
from pathlib import Path

# Disable protobuf version check across all tests
os.environ["TEMPORARILY_DISABLE_PROTOBUF_VERSION_CHECK"] = "true"

# Ensure repo root is on sys.path
repo_root = str(Path(__file__).resolve().parent.parent)
if repo_root not in sys.path:
    sys.path.insert(0, repo_root)

import pytest

@pytest.fixture(autouse=True)
def clean_noninferential_env():
    old = os.environ.get("PHASE8E_NONINFERENTIAL")
    yield
    if old is None:
        os.environ.pop("PHASE8E_NONINFERENTIAL", None)
    else:
        os.environ["PHASE8E_NONINFERENTIAL"] = old

