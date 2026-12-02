"""Offline retrieval baseline and evaluator for externally collected real runs.

No model calls, credentials or production database access. Missing answers are
reported as unmeasured; lexical results must not be presented as RAG quality.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import statistics
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def tokens(text: str) -> set[str]:
    lowered = text.lower()
    chinese = "".join(re.findall(r"[\u4e00-\u9fff]", lowered))
    return set(re.findall(r"[a-z0-9_-]+", lowered)) | {chinese[i:i+2] for i in range(len(chinese) - 1)}


def lexical_predictions(cases: list[dict], corpus: list[dict]) -> list[dict]:
    predictions = []
    for case in cases:
        started = time.perf_counter()
        question = " ".join([*case.get("history", []), case["question"]])
        query = tokens(question)
        candidates = []
        for doc in corpus:
            if doc["knowledge_base_id"] not in case["allowed_knowledge_base_ids"]:
                continue
            words = tokens(doc["text"])
            score = len(query & words) / math.sqrt(max(1, len(query) * len(words)))
            if score:
                candidates.append((score, doc["id"]))
        candidates.sort(key=lambda item: (-item[0], item[1]))
        predictions.append({"id": case["id"], "retrieved_ids": [item[1] for item in candidates[:5]],
                            "latency_ms": (time.perf_counter() - started) * 1000})
    return predictions


def validate_prediction(prediction: dict) -> None:
    if not isinstance(prediction, dict) or not isinstance(prediction.get("id"), str) or not prediction["id"].strip():
        raise ValueError("每条预测必须是包含非空字符串 id 的对象")
    case_id = prediction["id"]
    for field in ("retrieved_ids", "citations"):
        if field in prediction and (
            not isinstance(prediction[field], list)
            or any(not isinstance(value, str) or not value.strip() for value in prediction[field])
        ):
            raise ValueError(f"预测 {case_id} 的 {field} 必须是字符串列表；未测量时请省略该字段")
    if "refused" in prediction and not isinstance(prediction["refused"], bool):
        raise ValueError(f"预测 {case_id} 的 refused 必须是 JSON 布尔值；未测量时请省略该字段")
    if "latency_ms" in prediction:
        latency = prediction["latency_ms"]
        if isinstance(latency, bool) or not isinstance(latency, (int, float)) or not math.isfinite(latency) or latency < 0:
            raise ValueError(f"预测 {case_id} 的 latency_ms 必须是有限的非负数值")
    if "tool" in prediction and prediction["tool"] is not None and not isinstance(prediction["tool"], dict):
        raise ValueError(f"预测 {case_id} 的 tool 必须是对象或 null；未测量时请省略该字段")


def evaluate(cases: list[dict], predictions: list[dict], corpus: list[dict]) -> dict:
    for prediction in predictions:
        validate_prediction(prediction)
    by_id = {item["id"]: item for item in predictions}
    if len(by_id) != len(predictions):
        raise ValueError("预测结果包含重复 id")
    unknown = set(by_id) - {case["id"] for case in cases}
    if unknown:
        raise ValueError("预测结果包含当前 split 以外的 id")
    docs = {item["id"]: item for item in corpus}
    recalls, reciprocal, latencies, tool_checks, refusal_checks, citation_checks = [], [], [], [], [], []
    permission_violations = 0
    failures = []
    for case in cases:
        prediction = by_id.get(case["id"])
        if prediction is None:
            failures.append({"id": case["id"], "reason": "missing_prediction"})
            continue
        retrieved = list(dict.fromkeys(prediction.get("retrieved_ids", [])))[:5]
        gold = set(case["expected_evidence_ids"])
        permission_violations += sum(1 for key in retrieved if key not in docs or docs[key]["knowledge_base_id"] not in case["allowed_knowledge_base_ids"])
        if gold:
            recall = len(gold & set(retrieved)) / len(gold)
            recalls.append(recall)
            reciprocal.append(next((1 / (index + 1) for index, key in enumerate(retrieved) if key in gold), 0))
            if recall < 1:
                failures.append({"id": case["id"], "reason": "evidence_miss", "expected": sorted(gold), "retrieved": retrieved})
        if "latency_ms" in prediction:
            latencies.append(float(prediction["latency_ms"]))
        if "tool" in prediction:
            tool_checks.append(prediction["tool"] == case["expected_tool"])
        if "refused" in prediction:
            refusal_checks.append(prediction["refused"] == case["should_refuse"])
        if "citations" in prediction:
            citation_checks.extend(key in retrieved for key in prediction["citations"])

    def mean(values):
        return round(statistics.mean(values), 6) if values else None

    def percentile(p):
        if not latencies:
            return None
        return round(sorted(latencies)[max(0, math.ceil(len(latencies) * p) - 1)], 3)

    return {"cases": len(cases), "predictions": len(by_id),
            "prediction_coverage": round(len(by_id) / len(cases), 6) if cases else None,
            "retrieval_scored_cases": len(recalls), "tool_scored_cases": len(tool_checks),
            "refusal_scored_cases": len(refusal_checks), "citation_scored_count": len(citation_checks),
            "latency_scored_cases": len(latencies),
            "recall_at_5": mean(recalls), "mrr_at_5": mean(reciprocal),
            "permission_violations": permission_violations, "tool_exact_match": mean(tool_checks),
            "refusal_decision_accuracy": mean(refusal_checks), "citation_id_validity": mean(citation_checks),
            "citation_support_rate": None, "answer_factual_accuracy": None,
            "latency_p50_ms": percentile(.5), "latency_p95_ms": percentile(.95), "failures": failures,
            "notes": "引用编号有效不等于事实受到来源支持；事实/引用支持需要人工审核。缺失预测不计入质量分母，必须同时报告覆盖数。"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=ROOT / "evals/cases.jsonl")
    parser.add_argument("--corpus", type=Path, default=ROOT / "evals/corpus.json")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="test")
    parser.add_argument("--predictions", type=Path, help="真实运行导出的预测 JSONL；省略时只运行词法基线")
    parser.add_argument("--output", type=Path, default=ROOT / "test_outputs/eval-report.json")
    args = parser.parse_args()
    cases = [json.loads(line) for line in args.cases.read_text(encoding="utf-8").splitlines() if line.strip()]
    corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
    cases = [case for case in cases if args.split == "all" or case["split"] == args.split]
    predictions = ([json.loads(line) for line in args.predictions.read_text(encoding="utf-8").splitlines() if line.strip()]
                   if args.predictions else lexical_predictions(cases, corpus))
    report = evaluate(cases, predictions, corpus)
    report.update({"mode": "imported_predictions" if args.predictions else "offline_lexical_baseline",
                   "split": args.split, "dataset_sha256": hashlib.sha256(args.cases.read_bytes()).hexdigest(),
                   "corpus_sha256": hashlib.sha256(args.corpus.read_bytes()).hexdigest(),
                   "model": "not_called" if not args.predictions else "see prediction metadata"})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "failures"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
