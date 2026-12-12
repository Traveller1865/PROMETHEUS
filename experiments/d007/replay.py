"""Paired request-efficiency test: the six Directive 007-pre assessment requests, baseline format vs compact format.

Both arms carry the same information: the archived prompt is parsed back into its sections and re-rendered by
prometheus/cognition/compact.py. The checks are the ones registered in experiments/p000/assess.py before the first
assessment; they are unchanged. These cases are PRACTICE material: the local workflow's prompts were written knowing
how P-000 failed on them. Held-out evidence comes from run.py.

Usage: PYTHONPATH=. python experiments/d007/replay.py --out var/d007/replay.json [--arms baseline compact]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "experiments/p000")]
import assess as A  # noqa: E402
from prometheus.cognition.compact import constrain_tools, render, require_fields  # noqa: E402
from prometheus.cognition.engine import UNTRUSTED_KEYS  # noqa: E402
from prometheus.models import ModelError, ModelRequest  # noqa: E402
from prometheus.models.llamacpp import LlamaCppProvider  # noqa: E402

KEYFILE = Path.home() / "prometheus-runtime/run/api.key"


def parse(prompt: str) -> dict:
    ctx = {}
    for m in re.finditer(r"^([a-z_]+):\n(?:<untrusted_data>\n)?([\[{\"].*?)(?:\n</untrusted_data>)?(?=\n\n[a-z_]+:\n|\Z)",
                         prompt, re.S | re.M):
        ctx[m.group(1)] = json.loads(m.group(2))
    return ctx


def evidence_retained(ctx: dict, prompt: str) -> bool:
    """Every memory's id and full content, and the objective, survive compaction."""
    items = [m for k in ("operator_preferences", "relevant_experience", "validated_knowledge", "unverified_hypotheses")
             for m in ctx.get(k, [])]
    return all(json.dumps(m["content"], ensure_ascii=False)[1:-1] in prompt and m["id"] in prompt for m in items) and \
        json.dumps(ctx["objective"]["description"], ensure_ascii=False)[1:-1] in prompt


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--arms", nargs="*", default=["baseline", "compact"])
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    wf = json.loads((ROOT / "prometheus/workflows/local.json").read_text())
    prov = LlamaCppProvider("P-000", timeout=900, max_tokens=3072, api_key_file=KEYFILE, resource_limits={},
                            transcript_dir=ROOT / "var/d007/transcripts", check_context=True)
    rows = []
    for arm in a.arms:
        for cid, purpose, build, check in A.CASES:
            req = build()
            system, prompt, schema, cap = req["system"], req["prompt"], req["json_schema"], 1536 if purpose == "understand" else 3072
            ctx = parse(prompt)
            row = {"arm": arm, "case": cid, "purpose": purpose, "memories": sum(len(ctx.get(k, [])) for k in (
                "operator_preferences", "relevant_experience", "validated_knowledge", "unverified_hypotheses"))}
            if arm == "compact":
                system, prompt = render(wf["prompts"]["system"], wf["prompts"][purpose], ctx, UNTRUSTED_KEYS)
                names = [t["tool"] for t in ctx.get("capabilities", {}).get("available_tools", [])]
                schema = constrain_tools(require_fields(schema, wf["request"].get("required", {})), names)
                cap = wf["request"]["max_tokens"][purpose]
            row["evidence_retained"] = evidence_retained(ctx, prompt)
            row["prompt_chars"] = len(system) + len(prompt)
            if not a.dry:
                t0 = time.monotonic()
                try:
                    resp = prov.generate(ModelRequest(purpose=purpose, system=system, prompt=prompt, json_schema=schema,
                                                      max_tokens=cap))
                    tr = json.loads(sorted((ROOT / "var/d007/transcripts").glob("*.json"))[-1].read_text())
                    tm = tr["response"]["timings"]
                    row.update(latency_s=round(time.monotonic() - t0, 1), prompt_tokens=resp.usage.prompt_tokens,
                               output_tokens=resp.usage.completion_tokens, cached_tokens=tm["cache_n"],
                               prefill_tok_s=round(tm["prompt_per_second"], 1), gen_tok_s=round(tm["predicted_per_second"], 1),
                               resources=tr.get("resources"))
                    try:
                        row["checks"] = check(A.SCHEMAS[purpose].model_validate_json(resp.content), req)
                        row["schema_valid"] = True
                    except Exception as e:  # noqa: BLE001
                        row.update(schema_valid=False, error=str(e)[:300])
                except ModelError as e:
                    row.update(schema_valid=False, error=f"{e.kind}: {e}"[:300])
            rows.append(row)
            print(json.dumps(row), flush=True)
            if not a.dry:
                Path(a.out).parent.mkdir(parents=True, exist_ok=True)
                Path(a.out).write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
