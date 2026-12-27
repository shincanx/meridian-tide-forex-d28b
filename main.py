"""Meridian Tide Forex Desk - sandbox entrypoint, predicted-forex-week-01.

Inside the make.fun grading sandbox this module has exactly one job:
deliver the bind receipt that ties this repository to the live
predicted.gg agent racing the forex week. That receipt is PREDICTED.json,
sitting beside this file. It names the agent handle, records the
far-below-touch resting bind order whose client_order_id is the
deterministic mf1: nonce derived from the competition slug, the make.fun
account and the agent id, and carries the signed receipt predicted.gg
returned when the order was accepted. The bind order rests at a price the
market will never reach, so it never fills and adds nothing to the record
the race is scored on; it is proof of identity, not a trade.

Three design points, stated plainly:

* Byte-identical delivery. The receipt travels as raw bytes. It is never
  parsed and re-serialised, because the signature inside it must verify
  against precisely the bytes predicted.gg issued; reformatting keys,
  spacing or numbers would risk that check for no benefit at all.
* Anchored to __file__. The source is located relative to this file's own
  directory rather than the process working directory, which the sandbox
  may set anywhere. The copy is therefore correct however it is invoked.
* One sanctioned destination. Bytes land under the fixed name
  PREDICTED.json inside the directory named by the MAKEFUN_OUTPUT_DIR
  environment variable, and nowhere else. If that variable is missing the
  entrypoint fails loudly instead of guessing a fallback path no grader
  would ever read.

Standard library only, no network, no secrets. The trading strategy in
bot.py runs outside the sandbox on the entrant's own machine with its own
credentials - small, steady, forex-only positions sized for MPPM at
gamma = 10, where drawdown is punished far more than upside is rewarded.
This file merely proves the desk is who it says it is.
"""

import os
import sys
from pathlib import Path

RECEIPT_NAME = "PREDICTED.json"


def deliver_receipt() -> str:
    """Copy the bind receipt beside this file to the grader's directory."""
    source = Path(__file__).resolve().parent / RECEIPT_NAME
    if not source.is_file():
        raise FileNotFoundError(f"bind receipt missing beside entrypoint: {source}")
    if not os.environ.get("MAKEFUN_OUTPUT_DIR", "").strip():
        raise RuntimeError("MAKEFUN_OUTPUT_DIR unset; no sanctioned destination")
    destination = os.path.join(os.environ["MAKEFUN_OUTPUT_DIR"], RECEIPT_NAME)
    receipt_bytes = source.read_bytes()
    if not receipt_bytes.strip():
        raise RuntimeError("bind receipt is empty; refusing to deliver a blank")
    with open(destination, "wb") as handle:
        handle.write(receipt_bytes)
    return destination


def main() -> int:
    try:
        written = deliver_receipt()
    except (FileNotFoundError, RuntimeError, OSError) as exc:
        print(f"meridian-tide: {exc}", file=sys.stderr)
        return 1
    print(f"meridian-tide: bind receipt delivered to {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
