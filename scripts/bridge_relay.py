"""Stateless relay for the supervised provider (Directive 005 §6).

For each pending request, `next` copies ONLY that request into its own empty directory outside the project,
so a fresh responder (e.g. a new sub-agent per request) can be pointed at one file. `answer` submits the
responder's JSON from that directory through the normal bridge. The relay never edits content.

  python scripts/bridge_relay.py next   --bridge B --iso DIR [--wait 600] [--done-file F]
  python scripts/bridge_relay.py answer --bridge B --iso DIR --id ID --responder NAME

Isolation is procedural, not enforced by an OS sandbox: see docs/SUPERVISED_REASONING.md.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from prometheus.models import supervised  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["next", "answer"])
    ap.add_argument("--bridge", required=True)
    ap.add_argument("--iso", required=True)
    ap.add_argument("--id")
    ap.add_argument("--responder")
    ap.add_argument("--wait", type=float, default=600)
    ap.add_argument("--done-file")
    a = ap.parse_args()
    bridge, iso = Path(a.bridge), Path(a.iso)
    if a.action == "next":
        t0 = time.monotonic()
        while time.monotonic() - t0 < a.wait:
            # skip requests already answered but not yet archived by the provider
            items = [i for i in supervised.pending(bridge)
                     if not (bridge / "responses" / f"{i['id']}.json").exists()]
            if items:
                rid = items[0]["id"]
                d = iso / rid
                d.mkdir(parents=True, exist_ok=True)
                shutil.copy(bridge / "requests" / f"{rid}.json", d / "request.json")
                print(json.dumps({"id": rid, "purpose": items[0]["purpose"], "request": str(d / "request.json"),
                                  "response": str(d / "response.json")}))
                return 0
            if a.done_file and Path(a.done_file).is_file():
                print(json.dumps({"done": True, "summary": Path(a.done_file).read_text()[:2000]}))
                return 0
            time.sleep(1)
        print(json.dumps({"timeout": True}))
        return 1
    resp = iso / a.id / "response.json"
    content = resp.read_text()
    json.loads(content)
    supervised.answer(bridge, a.id, content, a.responder)
    print(f"answered {a.id} ({len(content)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
