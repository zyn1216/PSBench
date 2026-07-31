"""Calibrate formal task rubrics by evaluating each task's END image."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from photoshop_evaluators import PhotoshopEvaluator


ROOT = Path(__file__).resolve().parent


class RecoveryEvaluator(PhotoshopEvaluator):
    def __init__(self, *args: Any, rubric_folder: Path, **kwargs: Any) -> None:
        self.rubric_folder = rubric_folder.resolve()
        super().__init__(*args, **kwargs)

    def get_rubric_path(self) -> Path:
        configured = self.task_config.get("rubric_file")
        path = self.rubric_folder / (
            configured or f"{self.task_id}_rubric.json"
        )
        if not path.is_file():
            raise FileNotFoundError(f"Task rubric does not exist: {path}")
        return path.resolve()


def load_local_judge_config() -> dict[str, str | None]:
    result: dict[str, str | None] = {
        "model": os.getenv("PSBENCH_JUDGE_MODEL") or "gpt-5.4",
        "api_key": os.getenv("PSBENCH_JUDGE_API_KEY"),
        "base_url": os.getenv("PSBENCH_JUDGE_BASE_URL"),
    }
    if result["api_key"] and result["base_url"]:
        return result

    config_path = ROOT / "agents_config.json"
    if not config_path.is_file():
        return result
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return result

    agents = config.get("agents", [])
    if not isinstance(agents, list):
        return result
    candidates = [
        item for item in agents
        if isinstance(item, dict)
        and item.get("api_key")
        and item.get("base_url")
    ]
    preferred = next(
        (
            item for item in candidates
            if str(item.get("model_name", "")).lower() == "gpt-5.4"
        ),
        candidates[0] if candidates else None,
    )
    if preferred:
        result["api_key"] = result["api_key"] or preferred.get("api_key")
        result["base_url"] = result["base_url"] or preferred.get("base_url")
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate formal task rubrics using each task's END image."
    )
    parser.add_argument(
        "--task",
        required=True,
        help="A task ID, 'all', or 'failed' from the most recent summary.",
    )
    parser.add_argument(
        "--json-root",
        type=Path,
        default=ROOT / "tasks",
        help="Root containing formal task and rubric JSON files.",
    )
    parser.add_argument(
        "--asset-root",
        type=Path,
        default=ROOT / "tasks",
        help="Root containing the actual START and END image assets.",
    )
    parser.add_argument(
        "--report-root",
        type=Path,
        default=ROOT / "rubric_calibration",
        help="Directory for calibration reports.",
    )
    parser.add_argument(
        "--restart",
        action="store_true",
        help="Ignore an existing checkpoint and evaluate selected tasks again.",
    )
    return parser.parse_args()


def latest_summary(report_root: Path) -> Path | None:
    summaries = sorted(report_root.glob("calibration_summary_*.json"))
    return summaries[-1] if summaries else None


def select_task_ids(selection: str, report_root: Path) -> list[str]:
    if selection == "all":
        return [f"{number:03d}" for number in range(1, 601)]
    if selection == "failed":
        summary_path = latest_summary(report_root)
        if summary_path is None:
            raise FileNotFoundError("No previous calibration summary was found.")
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        return [str(task_id).zfill(3) for task_id in summary.get("failed_tasks", [])]
    try:
        number = int(selection)
    except ValueError as exc:
        raise ValueError("--task must be an ID, 'all', or 'failed'.") from exc
    if not 1 <= number <= 600:
        raise ValueError("Task ID must be between 1 and 600.")
    return [f"{number:03d}"]


def load_existing_results(report_root: Path) -> dict[str, dict[str, Any]]:
    checkpoint = report_root / "calibration_checkpoint.json"
    existing: dict[str, dict[str, Any]] = {}
    if checkpoint.is_file():
        try:
            data = json.loads(checkpoint.read_text(encoding="utf-8"))
            for item in data.get("results", []):
                if isinstance(item, dict) and item.get("task_id"):
                    existing[str(item["task_id"]).zfill(3)] = item
        except (OSError, json.JSONDecodeError):
            pass

    # Recover progress from per-task reports when an older run ended before it
    # had a chance to write a checkpoint.
    for number in range(1, 601):
        task_id = f"{number:03d}"
        if task_id in existing:
            continue
        reports = sorted((report_root / task_id).glob("evaluation_report_*.json"))
        if not reports:
            continue
        try:
            report = json.loads(reports[-1].read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        existing[task_id] = {
            "task_id": task_id,
            "passed": bool(report.get("passed")),
            "summary": report.get("summary", ""),
            "failed_requirements": report.get("failed_requirements", []),
            "evaluation_error": report.get("evaluation_error"),
            "report_file": str(reports[-1]),
        }
    return existing


def save_checkpoint(
    report_root: Path,
    judge_model: str | None,
    json_root: Path,
    asset_root: Path,
    results_by_id: dict[str, dict[str, Any]],
) -> None:
    ordered = [results_by_id[key] for key in sorted(results_by_id)]
    passed_tasks = [item["task_id"] for item in ordered if item.get("passed")]
    failed_tasks = [item["task_id"] for item in ordered if not item.get("passed")]
    data = {
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "judge_model": judge_model,
        "json_root": str(json_root),
        "asset_root": str(asset_root),
        "completed": len(ordered),
        "passed": len(passed_tasks),
        "passed_tasks": passed_tasks,
        "failed_tasks": failed_tasks,
        "results": ordered,
    }
    target = report_root / "calibration_checkpoint.json"
    temporary = report_root / "calibration_checkpoint.tmp"
    temporary.write_text(
        json.dumps(data, ensure_ascii=True, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(target)


def main() -> int:
    args = parse_args()
    json_root = args.json_root.resolve()
    asset_root = args.asset_root.resolve()
    report_root = args.report_root.resolve()
    report_root.mkdir(parents=True, exist_ok=True)

    task_ids = select_task_ids(args.task.lower(), report_root)
    judge = load_local_judge_config()
    if not judge["api_key"] or not judge["base_url"]:
        print(
            "Missing judge configuration. Set PSBENCH_JUDGE_API_KEY and "
            "PSBENCH_JUDGE_BASE_URL.",
            file=sys.stderr,
        )
        return 2

    existing = {} if args.restart else load_existing_results(report_root)
    results_by_id: dict[str, dict[str, Any]] = {
        task_id: item for task_id, item in existing.items() if task_id in task_ids
    }
    for index, task_id in enumerate(task_ids, start=1):
        if task_id in results_by_id:
            print(
                f"CALIBRATION_SKIP task={task_id} "
                f"passed={bool(results_by_id[task_id].get('passed'))}",
                flush=True,
            )
            continue
        print(f"CALIBRATING task={task_id} index={index}/{len(task_ids)}", flush=True)
        try:
            recovery_folder = json_root / task_id
            asset_folder = asset_root / task_id
            task_path = recovery_folder / f"{task_id}.json"
            task_config = json.loads(task_path.read_text(encoding="utf-8"))
            expected_name = task_config.get("reference_output", {}).get("expected_file")
            if not expected_name:
                raise ValueError(
                    f"Task {task_id} has no reference_output.expected_file"
                )
            end_path = asset_folder / expected_name
            task_report_folder = report_root / task_id
            evaluator = RecoveryEvaluator(
                task_folder=str(asset_folder),
                result_folder=str(task_report_folder),
                task_config=task_config,
                rubric_folder=recovery_folder,
                model=str(judge["model"]),
                api_key=str(judge["api_key"]),
                base_url=str(judge["base_url"]),
            )
            report = evaluator.evaluate(str(end_path))
            item = {
                "task_id": task_id,
                "passed": bool(report.get("passed")),
                "summary": report.get("summary", ""),
                "failed_requirements": report.get("failed_requirements", []),
                "evaluation_error": report.get("evaluation_error"),
                "report_file": report.get("report_file"),
            }
        except Exception as exc:
            item = {
                "task_id": task_id,
                "passed": False,
                "summary": "Calibration could not be completed for this task.",
                "failed_requirements": [],
                "evaluation_error": f"{type(exc).__name__}: {exc}",
                "report_file": None,
            }
        results_by_id[task_id] = item
        save_checkpoint(
            report_root, judge["model"], json_root, asset_root, results_by_id
        )
        print(
            f"CALIBRATION_RESULT task={task_id} passed={item['passed']}",
            flush=True,
        )

    results = [results_by_id[task_id] for task_id in task_ids]
    passed_tasks = [item["task_id"] for item in results if item["passed"]]
    failed_tasks = [item["task_id"] for item in results if not item["passed"]]
    summary = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "judge_model": judge["model"],
        "json_root": str(json_root),
        "asset_root": str(asset_root),
        "passed": len(passed_tasks),
        "total": len(results),
        "passed_tasks": passed_tasks,
        "failed_tasks": failed_tasks,
        "results": results,
    }
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    summary_path = report_root / f"calibration_summary_{timestamp}.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=True, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"CALIBRATION_COMPLETE passed={len(passed_tasks)} total={len(results)}",
        flush=True,
    )
    print(f"CALIBRATION_SUMMARY {summary_path}", flush=True)
    return 0 if not failed_tasks else 1


if __name__ == "__main__":
    raise SystemExit(main())
