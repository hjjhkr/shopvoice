"""Pre-deploy check, run by sync.sh with the repo's venv BEFORE the live service is restarted on new code.

Exit 0: the new code can be served. Anything else: sync.sh rolls back and does not restart.
Checks: every module compiles; the MCP server and the agent graph import and build; the Streamlit page runs
headless (both views) without an exception.

    cd <repo> && .venv/bin/python <this file>
"""
import compileall
import sys
import traceback
from pathlib import Path

ROOT = Path.cwd()
APP = ROOT / "src" / "voice_agent" / "ui" / "app.py"
sys.path.insert(0, str(ROOT / "src"))      # check this checkout's code, whatever the venv's editable install points at


def fail(step: str, detail: str) -> None:
    print(f"PRECHECK FAILED at {step}: {detail}")
    sys.exit(1)


if not APP.exists():
    fail("entry point", f"{APP.relative_to(ROOT)} is missing (the service runs this file)")

if not compileall.compile_dir(str(ROOT / "src"), quiet=1):
    fail("compile", "a module under src/ has a syntax error (see above)")

try:
    import voice_agent.mcp_server.server  # noqa: F401  - spawned by the app as `python -m voice_agent.mcp_server.server`
    from voice_agent.graph.build import build_graph
    build_graph()
except Exception:  # noqa: BLE001
    fail("import", traceback.format_exc(limit=3))

from streamlit.testing.v1 import AppTest  # noqa: E402

for view in ("🛍 Shopper view", "🛠 Developer view"):
    at = AppTest.from_file(str(APP), default_timeout=120)
    at.session_state["view_choice"] = view
    try:
        at.run()
    except Exception:  # noqa: BLE001
        fail(f"page ({view})", traceback.format_exc(limit=3))
    if at.exception:
        fail(f"page ({view})", " | ".join(str(e.value)[:300] for e in at.exception))

print("PRECHECK OK")
