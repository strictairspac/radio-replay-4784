import argparse
import os

from app.domain.contracts import PROFILE


def parser():
    root = argparse.ArgumentParser(prog="python3 -m app", description=PROFILE["summary"])
    root.add_argument("--db", default=os.environ.get("CATALOG_DB", "data/catalog.sqlite3"),
                      help="SQLite state file")
    root.add_argument("--actor", default="local-operator")
    root.add_argument("--role", choices=("editor", "publisher", "viewer"), default="publisher")
    commands = root.add_subparsers(dest="command", required=True)
    for name, help_text in {
        "seed": "Load the local sample data", "profile": "Print fields and operation names",
        "demo": "Run the sample catalog and query cases", "status": "Check database and active generation",
        "releases": "Inspect release and policy history",
    }.items():
        commands.add_parser(name, help=help_text)
    search = commands.add_parser("search", help="Run a query from JSON")
    search.add_argument("input")
    search.add_argument("--observe", action="store_true")
    preview = commands.add_parser("preview", help="Preview a staged policy on a draft snapshot")
    preview.add_argument("input")
    for name in ("ingest", "stage", "publish", "rollback", "operate"):
        edit = commands.add_parser(name, help="Apply a versioned JSON change")
        edit.add_argument("input")
        edit.add_argument("--key", required=True, help="Retry key, unique per actor")
    responses = commands.add_parser("feedback", help="Record feedback on a visible result")
    responses.add_argument("input")
    metrics = commands.add_parser("measurements", help="Read indicators for a released version")
    metrics.add_argument("generation", type=int)
    changes = commands.add_parser("deltas", help="Page through staged change metadata")
    changes.add_argument("--after", type=int, default=0)
    changes.add_argument("--ceiling", type=int)
    changes.add_argument("--limit", type=int, default=25)
    handover_open = commands.add_parser("handover-open", help="Open a pinned shift handover sheet")
    handover_open.add_argument("--page-size", type=int, default=500)
    handover_status = commands.add_parser("handover", help="Read handover sheet progress")
    handover_status.add_argument("--sheet", required=True)
    handover_page = commands.add_parser("handover-page", help="Read one pinned handover page")
    handover_page.add_argument("--sheet", required=True)
    handover_page.add_argument("--page", type=int, default=0)
    verify = commands.add_parser("handover-verify", help="Mark one handover page as verified")
    verify.add_argument("--sheet", required=True)
    verify.add_argument("--version", type=int, required=True)
    verify.add_argument("--page", type=int, required=True)
    for name, help_text in {"handover-reversion": "Swap the sheet to the latest publication",
                            "handover-sign": "Sign the handover sheet after verification"}.items():
        action = commands.add_parser(name, help=help_text)
        action.add_argument("--sheet", required=True)
        action.add_argument("--version", type=int, required=True)
    events = commands.add_parser("audit", help="Read the mutation trail")
    events.add_argument("--after", type=int, default=0)
    serve = commands.add_parser("serve", help="Start the standard-library HTTP service")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", default=8000, type=int)
    serve.add_argument("--seed", action="store_true")
    return root
