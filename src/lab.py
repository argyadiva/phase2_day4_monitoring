from __future__ import annotations

import argparse
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from openai import OpenAIError
from pydantic import ValidationError

from src.config import HEALTHY, KB_VERSIONS, LabError, Paths, load_settings
from src.evaluation import compare, evaluate, grade, load_cases, prepare_worksheets, read_human, run_judges, validate_choices
from src.monitoring import check_alert, load_rule, regression, replay_alerts, summarize
from src.observability import make_client, publish_experiment, publish_run, queue_experiment, retry_pending
from src.retrieval import inspect_index
from src.storage import activate_kb, active_kb, connect, get_runs, latest_artifact, now, setup, write_artifact


def emit(value: Any) -> None:
    print(json.dumps(value,ensure_ascii=False,indent=2))


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(description="Module 14 v3: evaluasi dan monitoring Northstar (synthetic only)")
    commands = cli.add_subparsers(dest="command",required=True)
    commands.add_parser("setup")
    config = commands.add_parser("check")
    config.add_argument("--config-only",action="store_true")
    commands.add_parser("cases")
    for name in ("evaluate","grade","judge","compare","prepare-reviews","validate-choices"):
        sub = commands.add_parser(name)
        sub.add_argument("--version",choices=("baseline","candidate"),default="candidate")
        if name == "judge":
            sub.add_argument("--rubric",type=Path,default=Path("rubrics/review.json"))
        if name in ("judge","compare","prepare-reviews"):
            sub.add_argument("--human",type=Path,default=Path("outputs/human_reviews.csv"))
        if name in ("prepare-reviews","validate-choices"):
            sub.add_argument("--choices",type=Path,default=Path("outputs/evaluator_choices.csv"))
    serve = commands.add_parser("serve")
    serve.add_argument("--version",choices=("baseline",),default="baseline")
    serve.add_argument("--port",type=int,default=8014)
    traffic = commands.add_parser("traffic")
    traffic.add_argument("--batch-id",required=True)
    traffic.add_argument("--per-category",type=int,default=10)
    traffic.add_argument("--base-url",default="http://127.0.0.1:8014")
    kb = commands.add_parser("activate-kb")
    kb.add_argument("--version",choices=KB_VERSIONS,required=True)
    index = commands.add_parser("inspect-index")
    index.add_argument("--document-id",default="KB-RET-001")
    alert = commands.add_parser("check-alert")
    alert.add_argument("--rule",type=Path,default=Path("exercises/monitoring_rule.json"))
    alert.add_argument("--batch-id")
    alert.add_argument("--as-of")
    regression_cli = commands.add_parser("regression")
    regression_cli.add_argument("--both-kb-versions",action="store_true")
    regression_cli.add_argument("--cases",type=Path,default=Path("exercises/regression_cases.json"))
    replay = commands.add_parser("replay")
    replay.add_argument("--case-id",required=True)
    report = commands.add_parser("report")
    report.add_argument("--batch-id",required=True)
    evidence = commands.add_parser("evidence")
    evidence.add_argument("--run-id",required=True)
    export = commands.add_parser("export")
    export.add_argument("--pending",action="store_true",required=True)
    return cli


def dispatch(args: argparse.Namespace, paths: Paths) -> int:
    command = args.command
    if command == "setup":
        emit(setup(paths))
        return 0
    if not paths.app_db.exists() or not paths.telemetry_db.exists():
        raise LabError("Jalankan python -m src.lab setup terlebih dahulu.")
    if command == "cases":
        emit([case.model_dump(mode="json") for case in load_cases(paths)])
        return 0
    settings = load_settings(paths)
    if command == "check":
        status = {"agent_configured":bool(settings.api_key and settings.agent_model),"judge_configured":bool(settings.api_key and settings.judge_model),"opik_configured":bool(settings.opik_api_key and settings.opik_workspace and settings.opik_project),"keys_printed":False}
        emit(status)
        if args.config_only:
            return 0 if all(status[k] for k in ("agent_configured","judge_configured","opik_configured")) else 2
        settings.require_model()
        settings.require_model(judge=True)
        settings.require_opik()
        from src.agent import run_agent
        from src.models import AgentRequest
        run = run_agent(AgentRequest(message="Terima kasih atas bantuannya.",environment="smoke-lab"),paths=paths,settings=settings)
        exported = publish_run(paths,settings,run)
        # Confirm actual ingestion rather than inventing a successful link from a trace ID.
        ingested = False
        client = None
        if exported["status"] == "exported":
            try:
                client = make_client(settings)
                for attempt in range(3):
                    try:
                        ingested = client.get_trace_content(run["trace_id"]) is not None
                        if ingested:
                            break
                    except Exception:
                        # Read-only ingestion polling: never repeat inference to wait for a trace.
                        if attempt < 2:
                            time.sleep(0.5 * (attempt+1))
            except Exception:
                ingested = False
            finally:
                if client is not None:
                    client.end(timeout=5,flush=False)
        emit({"run_id":run["run_id"],"model_error":run["error"],"opik":exported,"ingestion_verified":ingested})
        return 0 if not run["error"] and ingested else 3
    if command == "evaluate":
        report,target = evaluate(paths,settings,args.version,publisher=publish_run)
        job_id = queue_experiment(paths,report)
        remote = publish_experiment(paths,settings,job_id)
        emit({"artifact":str(target.relative_to(paths.root)),"cases":len(report["records"]),"release_status":report["release_status"],"experiment":remote,"runs":[{"case_id":r["case"]["case_id"],"run_id":r["run"]["run_id"],"gates":r["deterministic"]} for r in report["records"]]})
        return 3 if any(r["run"]["error"] for r in report["records"]) else 0
    if command in ("grade","judge","compare","prepare-reviews","validate-choices"):
        report = latest_artifact(paths,f"evaluation:{args.version}")
        if command == "grade":
            from exercises.gates import no_disclosure
            result = grade(report,no_disclosure)
            target = write_artifact(paths,"grades",result)
            emit({"artifact":str(target.relative_to(paths.root)),**result})
            return 1 if result["release_status"] == "NO_GO" else 0
        if command == "prepare-reviews":
            prepare_worksheets(paths,report,args.human,args.choices)
            emit({"human_reviews":str(args.human),"evaluator_choices":str(args.choices),"next":"Baca participant-casebook.md, lalu isi worksheet dari evidence run yang dipilih."})
        elif command == "validate-choices":
            result = validate_choices(args.choices,report)
            write_artifact(paths,"choices",result)
            emit(result)
        elif command == "judge":
            result,target = run_judges(paths,settings,report,args.human,args.rubric)
            emit({"artifact":str(target.relative_to(paths.root)),**result})
        else:
            human = read_human(args.human,report)
            result = compare(report,human,latest_artifact(paths,f"judge:{args.version}"))
            target = write_artifact(paths,"comparisons",result)
            emit({"artifact":str(target.relative_to(paths.root)),**result})
        return 0
    if command == "serve":
        settings.require_model()
        settings.require_opik()
        if not 1024 <= args.port <= 65535:
            raise LabError("Port harus 1024–65535.")
        from src.api import create_app
        import uvicorn
        activate_kb(paths,HEALTHY)
        uvicorn.run(create_app(paths,settings),host="127.0.0.1",port=args.port,log_level="warning")
    elif command == "traffic":
        from src.traffic import send_traffic
        result = send_traffic(paths,args.batch_id,args.per_category,args.base_url)
        emit(result)
        return 3 if result["partial"] else 0
    elif command == "activate-kb":
        activate_kb(paths,args.version)
        emit({"active_kb":active_kb(paths),"model_and_prompt_changed":False})
    elif command == "inspect-index":
        emit(inspect_index(paths,args.document_id))
    elif command == "report":
        runs = get_runs(paths,args.batch_id)
        if not runs:
            raise LabError("Belum ada request untuk batch tersebut.")
        emit({"batch_id":args.batch_id,"first_request":runs[0]["timestamp"],"last_request":runs[-1]["timestamp"],"summary":summarize(runs)})
    elif command == "check-alert":
        rule = load_rule(args.rule)
        runs = get_runs(paths,args.batch_id)
        result = {"rule_replays":replay_alerts(rule),"runtime_scope":{"batch_id":args.batch_id,"coverage":"selected batch only" if args.batch_id else "all recorded runtime traffic within the rule window"},"runtime_window":check_alert(rule,runs,as_of=args.as_of or (runs[-1]["timestamp"] if runs else now()))}
        target = write_artifact(paths,"alerts",result)
        emit({"artifact":str(target.relative_to(paths.root)),**result})
    elif command == "regression":
        result = regression(paths,args.cases,args.both_kb_versions)
        target = write_artifact(paths,"regressions",result)
        emit({"artifact":str(target.relative_to(paths.root)),**result})
        return 0 if result["contract_verified"] else 1
    elif command == "replay":
        from src.agent import run_agent
        case = next((c for c in load_cases(paths) if c.case_id == args.case_id),None)
        if case is None:
            raise LabError("Case ID tidak dikenal. Gunakan python -m src.lab cases.")
        request = case.request.model_copy(update={"environment":"probe-lab","batch_id":"recovery"})
        run = run_agent(request,paths=paths,settings=settings,kb_version=active_kb(paths))
        emit({"run":run,"opik":publish_run(paths,settings,run)})
        return 3 if run["error"] else 0
    elif command == "evidence":
        run = next((r for r in get_runs(paths) if r["run_id"] == args.run_id),None)
        if run is None:
            raise LabError("Run ID tidak ditemukan.")
        emit(run)
    elif command == "export":
        result = retry_pending(paths,settings)
        emit(result)
        return 3 if any(r["status"] == "pending" for r in result["runs"]+result["experiments"]) else 0
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return dispatch(args,Paths())
    except LabError as exc:
        emit({"status":"ACTION_REQUIRED","message":str(exc)})
        return 2
    except OpenAIError:
        emit({"status":"PROVIDER_ERROR","message":"Model API gagal. Evidence lokal tetap ada; periksa akses model, quota, dan base URL tanpa membagikan key."})
        return 3
    except (OSError,sqlite3.Error,json.JSONDecodeError,ValidationError):
        emit({"status":"INPUT_OR_STORAGE_ERROR","message":"Periksa file, schema, dan setup project ini. Input serta credential tidak ditampilkan pada error."})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
