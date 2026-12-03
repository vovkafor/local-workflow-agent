import argparse
import json
import sys
from pathlib import Path

from .contracts import Decision
from .engine import Engine


def main() -> None:
    parser = argparse.ArgumentParser(description="Local Workflow Agent")
    parser.add_argument("--state", default=".runtime/default")
    parser.add_argument("--site", default="http://127.0.0.1:8765")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--mode", choices=["fixture", "local"], default="fixture")
    create = sub.add_parser("create")
    create.add_argument("task")
    create.add_argument("--mode", choices=["fixture", "local"], default="fixture")
    create.add_argument("--transport", choices=["playwright", "http-fixture"], default="playwright")
    create.add_argument("--strategy", choices=["routed", "single"], default="routed")
    advance = sub.add_parser("advance")
    advance.add_argument("run_id")
    advance.add_argument("--approve")
    advance.add_argument("--reject")
    advance.add_argument("--fault", choices=["before_prepare", "after_approval", "after_extract", "after_proposals", "after_operation", "before_write", "after_write", "after_result", "before_verify", "after_verify"])
    status = sub.add_parser("status")
    status.add_argument("run_id")
    args = parser.parse_args()
    if args.command == "serve":
        from .server import serve as start
        start(args.state, args.port, args.mode)
        return
    engine = Engine(Path(args.state), args.site)
    try:
        if args.command == "create":
            result = engine.create(args.task, args.mode, args.transport, args.strategy)
        elif args.command == "advance":
            if args.approve and args.reject:
                parser.error("Choose approve or reject")
            if args.fault:
                with engine.store.worker():
                    run = engine.store.get(args.run_id)
                    run["fault"] = args.fault
                    engine.store.save(run)
            decision = Decision(approved=not bool(args.reject), digest=args.approve or args.reject) if args.approve or args.reject else None
            result = engine.advance(args.run_id, decision)
        else:
            result = engine.store.get(args.run_id)
            result["events"] = engine.store.events(args.run_id)
        print(json.dumps(result, indent=2))
        if args.command != "status" and result["stage"] in ("blocked", "failed"):
            sys.exit(1)
    finally:
        engine.close()


if __name__ == "__main__":
    main()
