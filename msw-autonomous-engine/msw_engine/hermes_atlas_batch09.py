"""MSW Atlas: next five already-staged candidates, no downloads or external calls.

This is a deliberately bounded extra wave. It reuses the audited, pinned,
offline-only activation path in hermes_legacy_activate, which enforces:
  - original Atlas VERIFIED receipts and source hashes
  - owner opt-outs and quarantine
  - native Hermes scanner and isolated registration test
  - no automatic hooks, dependencies, capabilities or payments
  - atomic selection update and config readback

A candidate that fails any check stays isolated. No force-enable.
"""
import json
import os
from pathlib import Path

SERVICE = "srv-dbltdb9srm7s73ec0v00"
CANDIDATES = (
    "emotion-chip",
    "tracekit",
    "pomelu",
    "webly",
    "getyoutubetranscript",
)
RUN_ID = "msw-atlas-five-20261214-r1"


def main():
    if os.environ.get("RENDER_SERVICE_ID") != SERVICE:
        return
    # python -I removes project paths from sys.path: load the exact sibling module.
    from importlib.util import module_from_spec,spec_from_file_location
    helper=Path(__file__).resolve().with_name("hermes_legacy_activate.py")
    if not helper.is_file() or helper.is_symlink():
        print("MSWATLAS5 HOLD "+json.dumps({"reason":"helper_missing"}),flush=True)
        return
    spec=spec_from_file_location("msw_atlas5_legacy_helpers",helper)
    if spec is None or spec.loader is None:
        print("MSWATLAS5 HOLD "+json.dumps({"reason":"helper_loader"}),flush=True)
        return
    legacy=module_from_spec(spec)
    spec.loader.exec_module(legacy)
    state = legacy.BASE / RUN_ID
    legacy.STATE = state
    legacy.LOW_RISK = frozenset(CANDIDATES)
    print("MSWATLAS5 START " + json.dumps({"candidates": CANDIDATES, "run": RUN_ID}), flush=True)
    try:
        # Legacy helper accepts only actual installed pinned Atlas plugin trees.
        # Its existing restrictions still veto any sensitive or risky candidate.
        legacy.main()
        receipt = state / "receipt.json"
        if receipt.is_file() and not receipt.is_symlink() and receipt.stat().st_size < 4096:
            record = json.loads(receipt.read_text(encoding="utf-8"))
            names = record.get("names", [])
            if (isinstance(names, list) and set(names).issubset(CANDIDATES)
                    and record.get("state") == "configured_enabled"):
                print("MSWATLAS5 CONFIGURED " + json.dumps({"count": len(names), "names": names, "readback": "verified_by_legacy"}), flush=True)
                return
        print("MSWATLAS5 HOLD " + json.dumps({"reason": "no_new_configured_receipt"}), flush=True)
    except Exception as exc:
        # Avoid leaking source contents, tokens, file paths or customer data.
        print("MSWATLAS5 HOLD " + json.dumps({"reason": type(exc).__name__}), flush=True)


if __name__ == "__main__":
    main()
