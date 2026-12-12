"""Check tool call and result pairs in a saved Bub JSONL tape."""

import argparse
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any


def _tool_batch(entry: object) -> tuple[str, str, list] | None:
    if not isinstance(entry, dict) or not isinstance(entry.get("kind"), str):
        raise ValueError("invalid_entry")
    kind = entry["kind"]
    if kind not in ("tool_call", "tool_result"):
        return None

    meta = entry.get("meta")
    run_id = meta.get("run_id") if isinstance(meta, dict) else None
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("missing_run_id")

    field = "calls" if kind == "tool_call" else "results"
    payload = entry.get("payload")
    items = payload.get(field) if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise ValueError(f"invalid_{field}")
    if kind == "tool_call" and (not items or not all(isinstance(call, dict) for call in items)):
        raise ValueError("invalid_calls")
    return kind, run_id, items


def audit(lines: Iterable[bytes]) -> dict[str, Any]:
    """Match each result batch with the latest unanswered call batch of its run."""
    pending: dict[str, tuple[int, int]] = {}
    issues: list[dict[str, Any]] = []
    calls = results = paired = unknown = invalid_lines = 0

    def mark_missing(run_id: str, line: int, expected: int, received: int = 0) -> None:
        for position in range(received + 1, expected + 1):
            issues.append({"code": "missing_result", "run_id": run_id, "line": line, "position": position})

    for line, raw in enumerate(lines, start=1):
        if not raw.strip():
            continue
        try:
            entry = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, RecursionError):
            issues.append({"code": "invalid_json", "line": line})
            invalid_lines += 1
            continue
        try:
            batch = _tool_batch(entry)
        except ValueError as error:
            issues.append({"code": str(error), "line": line})
            invalid_lines += 1
            continue
        if batch is None:
            continue

        kind, run_id, items = batch
        # 同一会话可交错写入多个步骤。只按 run_id 配对，批内顺序沿用原始数组。
        previous = pending.pop(run_id, None)
        if kind == "tool_call":
            if previous is not None:
                mark_missing(run_id, *previous)
            calls += len(items)
            pending[run_id] = (line, len(items))
            continue

        call_line, expected = previous if previous is not None else (None, 0)
        results += len(items)
        paired += min(expected, len(items))
        if call_line is not None:
            mark_missing(run_id, call_line, expected, len(items))
        for position, result in enumerate(items, start=1):
            location = {"run_id": run_id, "line": line, "position": position}
            if position > expected:
                issues.append({"code": "extra_result", **location})
            elif (
                isinstance(result, dict)
                and result.get("kind") == "unknown"
                and isinstance(result.get("message"), str)
            ):
                # 未知结果已经占位。它能与调用配对，但无法证明工具的实际执行状态。
                unknown += 1
                issues.append({"code": "unknown_result", "call_line": call_line, **location})

    for run_id, (line, expected) in pending.items():
        mark_missing(run_id, line, expected)

    return {
        "calls": calls,
        "results": results,
        "paired": paired,
        "missing": calls - paired,
        "extra": results - paired,
        "unknown": unknown,
        "invalid_lines": invalid_lines,
        "issues": issues,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tape", type=Path, help="Path to a JSONL tape snapshot")
    args = parser.parse_args()
    try:
        with args.tape.open("rb") as lines:
            report = audit(lines)
    except OSError as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    if report["invalid_lines"]:
        return 2
    return int(bool(report["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
