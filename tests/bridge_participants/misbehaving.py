"""Protocol failures, chosen by the first argument."""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _client import call, finish, read_task  # noqa: E402

mode = sys.argv[1]
read_task()
if mode == "not-json":
    print("hello", flush=True)
elif mode == "silent-exit":
    sys.exit(3)
elif mode == "bad-status":
    sys.stdout.write(json.dumps({"type": "outcome", "claimed_status": "excellent"}) + "\n")
    sys.stdout.flush()
elif mode == "unknown-call":
    try:
        call("filesystem.read_harness_records")
        finish("passed", "unknown call was allowed")
    except RuntimeError as err:
        finish("failed", "refused: " + str(err))
