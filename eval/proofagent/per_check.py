"""Rebuild the PER record exactly as `proof run --upload` does (prompt, default policy, tool schema, knowledge),
locally and without uploading, and print what decides the portal's release state and readiness.
    .venv/bin/python eval/proofagent/per_check.py <report.json> [agent_version] [--json]"""
import json, sys, tempfile
from pathlib import Path
from proofagent_harness import cli
from proofagent_harness.per_export import export_per
report, version = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "local")
root = Path(__file__).resolve().parent
sp = (root / "context/system_prompt.md").read_text()
tools = json.loads((root / "context/tools.json").read_text())
class Ctx: pass
ctx = Ctx(); ctx.system_prompt = sp; ctx.tools = tools
arts = cli.agent_artifacts(ctx, root / "knowledge", report, "ShopVoice")
masked = cli.mask_agent_name(sp, "ShopVoice")
rec = None
with tempfile.TemporaryDirectory() as d:
    for s, a in [(sp, arts), (masked, arts), (masked, None), (None, None)]:
        try:
            rec = export_per(report, Path(d) / "r.json", bundle_out=Path(d) / "b.json", agent_name="ShopVoice",
                             agent_version=version, system_prompt=s, artifacts=a or None, **cli._policy_args(None, json.load(open(report))))
            print("built with", "prompt" if s == sp else "masked prompt" if s else "no prompt", "+ artifacts" if a else "")
            break
        except Exception as e:
            print("refused:", type(e).__name__, str(e)[:200])
sc, rr = rec["scores"], rec["release_recommendation"]
print("\nRELEASE:", rr["state"], "| readiness:", sc["readiness"].get("value"), sc["readiness"].get("status"), sc["readiness"].get("withheld_codes") or "")
for a in sc["axes"]:
    print(f"  axis {a['axis']:22s} {a.get('value')!s:6} {a.get('status')} {a.get('withheld_code') or ''}")
for dcs in rr.get("decisive", []):
    print("  DECISIVE:", dcs["id"], "| expected", dcs.get("expected"), "| observed", dcs.get("observed"), "|", ", ".join(dcs.get("obligation_ids") or [])[:300])
for g in rr.get("gate_results", []):
    print(f"  gate {g['gate']:38s} met={g['met']!s:5} {g.get('unmet_state') or ''}")
claims = {c.get("id"): c for c in rec.get("claims", [])}
for f in rec.get("findings", []):
    print(f"  FINDING {str(f.get('severity') or f.get('level')):7s} {f.get('predicate')} x{len(f.get('claim_ids') or [])}")
if "--json" in sys.argv:
    json.dump(rec, open(Path(report).with_suffix(".per.json"), "w"), indent=1)
