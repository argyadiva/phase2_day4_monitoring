"""Run from project/: python -m src.lab --help."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.agent import run_agent
from src.common import ROOT, LabError, read, save, settings, uid
from src.judge import judge_saved, validate_human
from src.telemetry import attach_score


def output(value: dict) -> None:
    # ASCII JSON escapes survive Windows code pages and piped UTF-8 readers.
    print(json.dumps(value, indent=2, ensure_ascii=True))


def publish(run: dict, reference: bool) -> dict:
    if run.get("origin") == "prepared-example":
        raise LabError("Prepared examples cannot be published as live agent executions")
    if reference:
        from solution.instrumentation import publish as implementation
    else:
        from starter.instrumentation import publish as implementation
    return implementation(run, settings())


def execute(args: argparse.Namespace) -> int:
    config = settings()
    if args.command == "check":
        output({"API_KEY_loaded": bool(config.api_key), "AGENT_MODEL_set": bool(config.agent_model),
                "JUDGE_MODEL_set": bool(config.judge_model), "OPIK_API_KEY_loaded": bool(config.opik_api_key),
                "OPIK_WORKSPACE_set": bool(config.workspace), "OPIK_PROJECT_NAME_set": bool(config.project),
                "note": "Presence only; no network calls or access verification."})
        return 0
    if args.command == "run":
        run = run_agent(args.question, args.version, config)
        path = save("runs", run)
        result = {"run": str(path), "status": run["status"], "response": run["response"],
                  "run_id": run["run_id"], "trace_id": run["trace_id"]}
        if args.trace:
            receipt = publish(run, args.reference)
            receipt_path = save("receipts", {**receipt, "run_path": str(path)})
            result.update(telemetry=receipt, receipt=str(receipt_path))
        output(result)
        return 0 if run["status"] == "completed" and (not args.trace or result["telemetry"].get("verified")) else 1
    if args.command == "publish":
        run = read(args.run)
        receipt = publish(run, args.reference)
        path = save("receipts", {**receipt, "run_path": str(args.run)})
        output({"receipt": str(path), **receipt})
        return 0 if receipt.get("verified") else 1
    if args.command == "practice":
        paths = []
        for item in read(ROOT / "data/practice.json"):
            paths.append(str(save("practice", {**item, "run_id": uid(), "trace_id": uid(),
                                               "status": "completed", "origin": "prepared-example"})))
        output({"runs": paths, "note": "Prepared examples, not live agent evidence. Judge locally; do not publish."})
        return 0
    if args.command == "review":
        run = read(args.run)
        path = save("human", {"run_id": run["run_id"], "score": None, "reason": ""})
        output({"human": str(path), "instruction": "Fill score and reason before judge; preserve run_id."})
        return 0
    if args.command == "judge":
        run = read(args.run)
        human = validate_human(read(args.human), run)
        snapshot = save("human-snapshots", human)
        judgment = judge_saved(run, config)
        judgment.update(human_snapshot=str(snapshot), human=human)
        if judgment["status"] == "scored":
            judgment["score_difference"] = judgment["result"]["score"] - human["score"]
            judgment["agreement"] = judgment["score_difference"] == 0
        path = save("judgments", judgment)
        output({"judgment": str(path), **judgment})
        return 0 if judgment["status"] == "scored" else 1
    if args.command == "attach":
        run, judgment, receipt = read(args.run), read(args.judgment), read(args.receipt)
        if run.get("origin") == "prepared-example":
            raise LabError("Prepared examples cannot be published as live traces")
        result = attach_score(run, judgment, receipt, config)
        path = save("score-receipts", result)
        output({"score_receipt": str(path), **result})
        return 0 if result.get("verified") else 1
    if args.command == "batch":
        questions = read(args.questions)
        if not questions or len({q["id"] for q in questions}) != len(questions):
            raise LabError("Question list must be nonempty with unique IDs")
        items = []
        for question in questions:
            run = run_agent(question["question"], args.version, config)
            path = save("runs", run)
            receipt = publish(run, args.reference)
            receipt_path = save("receipts", {**receipt, "run_path": str(path)})
            items.append({"id": question["id"], "question": question["question"],
                          "run": str(path), "receipt": str(receipt_path),
                          "completed": run["status"] == "completed", "verified": receipt.get("verified", False)})
        path = save("batches", {"version": args.version, "items": items})
        output({"batch": str(path), "items": items})
        return 0 if all(i["completed"] and i["verified"] for i in items) else 1
    if args.command == "review-batch":
        batch = read(args.batch)
        rows = [{"run_id": read(Path(i["run"]))["run_id"], "score": None, "reason": ""}
                for i in batch["items"]]
        path = save("human", rows)
        output({"human": str(path), "instruction": "Inspect all saved responses and fill labels before judge-batch."})
        return 0
    if args.command == "judge-batch":
        batch, labels = read(args.batch), read(args.human)
        runs = [read(Path(i["run"])) for i in batch["items"]]
        if len(labels) != len(runs) or len({h["run_id"] for h in labels}) != len(labels):
            raise LabError("One unique independent human label is required per batch run")
        by_id = {h["run_id"]: h for h in labels}
        humans = [validate_human(by_id.get(r["run_id"], {}), r) for r in runs]
        snapshot = save("human-snapshots", humans)
        items = []
        for item, run, human in zip(batch["items"], runs, humans):
            judgment = judge_saved(run, config)
            judgment.update(human=human, human_snapshot=str(snapshot))
            judgment_path = save("judgments", judgment)
            receipt = read(Path(item["receipt"]))
            attachment = {"status": "NOT_ATTACHED", "verified": False}
            if judgment["status"] == "scored" and receipt.get("verified"):
                attachment = attach_score(run, judgment, receipt, config)
            items.append({"id": item["id"], "run_id": run["run_id"],
                          "judgment": str(judgment_path), "attachment": attachment})
        path = save("scored-batches", {"batch": str(args.batch), "items": items})
        output({"scored_batch": str(path), "items": items})
        return 0 if all(i["attachment"].get("verified") for i in items) else 1
    if args.command == "compare":
        before, after = read(args.before), read(args.after)
        if ([(i["id"], i["question"]) for i in before["items"]]
                != [(i["id"], i["question"]) for i in after["items"]]):
            raise LabError("Compare identical ordered questions; do not change the workload")
        scores = []
        for report_path, batch in ((args.before_scores, before), (args.after_scores, after)):
            mapped = {}
            if report_path:
                report = read(report_path)
                for item in report["items"]:
                    judgment = read(Path(item["judgment"]))
                    mapped[item["run_id"]] = judgment
                if set(mapped) != {read(Path(i["run"]))["run_id"] for i in batch["items"]}:
                    raise LabError("Score report must match its batch run IDs exactly")
            scores.append(mapped)
        rows = []
        for a, b in zip(before["items"], after["items"]):
            left, right = read(Path(a["run"])), read(Path(b["run"]))
            lscore, rscore = scores[0].get(left["run_id"], {}), scores[1].get(right["run_id"], {})
            rows.append({"id": a["id"], "before_run_id": left["run_id"], "after_run_id": right["run_id"],
                         "before_latency_ms": left["latency_ms"], "after_latency_ms": right["latency_ms"],
                         "before_response": left["response"], "after_response": right["response"],
                         "before_clarity": (lscore.get("result") or {}).get("score"),
                         "after_clarity": (rscore.get("result") or {}).get("score"),
                         "before_judge_latency_ms": lscore.get("latency_ms"),
                         "after_judge_latency_ms": rscore.get("latency_ms"),
                         "note": "Review clarity scores in Opik; missing scores are unscored, never zero."})
        path = save("comparisons", rows)
        output({"comparison": str(path), "rows": rows})
        return 0
    return 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    commands.add_parser("practice")
    for name in ("run", "publish", "review", "judge", "attach", "batch", "review-batch", "judge-batch", "compare"):
        sub = commands.add_parser(name)
        if name in ("run", "batch"):
            sub.add_argument("--version", choices=("baseline", "improved"), default="baseline")
        if name == "run":
            sub.add_argument("--question", default=read(ROOT / "data/questions.json")[0]["question"])
            sub.add_argument("--trace", action="store_true")
        if name in ("run", "publish", "batch"):
            sub.add_argument("--reference", action="store_true", help="Use completed reference instrumentation")
        if name in ("publish", "review", "judge", "attach"):
            sub.add_argument("--run", type=Path, required=True)
        if name == "judge":
            sub.add_argument("--human", type=Path, required=True)
        if name in ("review-batch", "judge-batch"):
            sub.add_argument("--batch", type=Path, required=True)
        if name == "judge-batch":
            sub.add_argument("--human", type=Path, required=True)
        if name == "attach":
            sub.add_argument("--judgment", type=Path, required=True)
            sub.add_argument("--receipt", type=Path, required=True)
        if name == "batch":
            sub.add_argument("--questions", type=Path, default=ROOT / "data/questions.json")
        if name == "compare":
            sub.add_argument("--before", type=Path, required=True)
            sub.add_argument("--after", type=Path, required=True)
            sub.add_argument("--before-scores", type=Path)
            sub.add_argument("--after-scores", type=Path)
    try:
        return execute(parser.parse_args())
    except (LabError, OSError, ValueError, KeyError, TypeError) as exc:
        output({"status": "INPUT_ERROR", "error_type": type(exc).__name__,
                "hint": str(exc) if isinstance(exc, LabError) else "Check paths and input JSON; see hands-on.md."})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
