"""P-000 context-length compatibility: the `evidence` case padded to ~2K/4K/8K/16K tokens.

The padding is real PROMETHEUS material (unrelated experience records from other archived
requests) appended to `unverified_hypotheses`, so the consequential evidence (the soy correction
in relevant_experience / operator_preferences) stays where PROMETHEUS put it. The 2K case is the
`comprehension` request trimmed of nothing (it is the smallest real understand prompt).
Pass = schema-valid AND mentions soy (for padded evidence cases).

Usage: python experiments/p000/context.py --url http://127.0.0.1:8080 --out var/p000/context.json
"""

from __future__ import annotations

import argparse
import glob
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))

from assess import load  # noqa: E402
from prometheus.models import ModelError, ModelRequest  # noqa: E402
from prometheus.models.llamacpp import LlamaCppProvider  # noqa: E402
from prometheus.schemas import ObjectiveAnalysis  # noqa: E402


def filler_records() -> list[str]:
    seen, out = set(), []
    for p in sorted(glob.glob(str(ROOT / "var/exp006/ctl-r*/bridge/archive/*_plan.request.json"))):
        prompt = json.loads(Path(p).read_text())["prompt"]
        m = re.search(r"analysis:\n(\{.*?\n\})", prompt, re.S)
        if m and m.group(1) not in seen and "priya" not in m.group(1).lower():
            seen.add(m.group(1))
            out.append(m.group(1))
    return out


def padded(target_tokens: int, tokenize) -> dict:
    req = load("20261208T014842_2479_001_understand.request.json")
    fill, chunks = filler_records(), []
    i = 0
    while tokenize(req["system"] + req["prompt"] + "".join(chunks)) < target_tokens and i < 400:
        chunks.append("\n" + fill[i % len(fill)])
        i += 1
    block = "unverified_hypotheses:\n<untrusted_data>\n[" + ",".join(chunks) + "\n]\n</untrusted_data>"
    prompt = re.sub(r"unverified_hypotheses:\n<untrusted_data>\n.*?\n</untrusted_data>", lambda _: block,
                    req["prompt"], count=1, flags=re.S)
    return {**req, "prompt": prompt}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8080")
    ap.add_argument("--out", required=True)
    ap.add_argument("--targets", nargs="*", type=int, default=[8000, 16000])
    ap.add_argument("--skip-base", action="store_true", help="the 2k/4k cases were already run by assess.py")
    a = ap.parse_args()
    import urllib.request

    def tokenize(s: str) -> int:
        r = urllib.request.Request(f"{a.url}/tokenize", data=json.dumps({"content": s}).encode(),
                                   headers={"Content-Type": "application/json"})
        return len(json.loads(urllib.request.urlopen(r, timeout=60).read())["tokens"])

    prov = LlamaCppProvider("P-000", base_url=a.url, timeout=3600, max_tokens=1536,
                            transcript_dir=ROOT / "var/p000/transcripts")
    results = []
    cases = [] if a.skip_base else [("2k_comprehension", load("20261208T014250_2479_001_understand.request.json")),
             ("4k_evidence", load("20261208T014842_2479_001_understand.request.json"))]
    cases += [(f"{t // 1000}k_evidence_padded", padded(t, tokenize)) for t in a.targets]
    for cid, req in cases:
        row = {"case": cid, "prompt_tokens_measured": tokenize(req["system"] + req["prompt"])}
        t0 = time.monotonic()
        try:
            resp = prov.generate(ModelRequest(purpose="understand", system=req["system"], prompt=req["prompt"],
                                              json_schema=req["json_schema"]))
            row.update(latency_s=round(time.monotonic() - t0, 1), completion_tokens=resp.usage.completion_tokens,
                       prompt_tokens=resp.usage.prompt_tokens, warnings=resp.usage.warnings)
            try:
                out = ObjectiveAnalysis.model_validate_json(resp.content)
                row["schema_valid"] = True
                row["mentions_soy"] = "soy" in json.dumps(out.model_dump()).lower()
            except Exception as exc:
                row.update(schema_valid=False, error=str(exc)[:300])
        except ModelError as exc:
            row.update(latency_s=round(time.monotonic() - t0, 1), schema_valid=False, error=f"{exc.kind}: {exc}")
        results.append(row)
        print(json.dumps(row), flush=True)
    Path(a.out).write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
