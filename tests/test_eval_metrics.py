import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("eval_module", Path(__file__).resolve().parents[1] / "scripts/evaluate_rag.py")
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)


def test_metrics_do_not_confuse_retrieval_with_generation_quality():
    cases = [{"id": "1", "expected_evidence_ids": ["a", "b"], "allowed_knowledge_base_ids": ["public"], "expected_tool": None, "should_refuse": False}]
    corpus = [{"id": "a", "knowledge_base_id": "public"}, {"id": "b", "knowledge_base_id": "public"}, {"id": "private", "knowledge_base_id": "private"}]
    report = evaluation.evaluate(cases, [{"id": "1", "retrieved_ids": ["private", "a"]}], corpus)
    assert report["recall_at_5"] == .5
    assert report["mrr_at_5"] == .5
    assert report["permission_violations"] == 1
    assert report["answer_factual_accuracy"] is None
    assert report["citation_support_rate"] is None


@pytest.mark.parametrize("field,value", [
    ("refused", "false"),
    ("refused", 1),
    ("latency_ms", -10),
    ("latency_ms", float("nan")),
    ("latency_ms", float("inf")),
    ("latency_ms", True),
    ("retrieved_ids", "public"),
    ("citations", "public"),
    ("tool", "lookup"),
])
def test_imported_predictions_reject_values_that_can_misreport_quality(field, value):
    cases = [{"id": "1", "expected_evidence_ids": [], "allowed_knowledge_base_ids": [],
              "expected_tool": None, "should_refuse": True}]
    with pytest.raises(ValueError, match=field):
        evaluation.evaluate(cases, [{"id": "1", field: value}], [])


def test_metric_denominators_expose_partial_measurement():
    cases = [{"id": key, "expected_evidence_ids": [], "allowed_knowledge_base_ids": [],
              "expected_tool": None, "should_refuse": False} for key in ("1", "2", "3")]
    report = evaluation.evaluate(cases, [
        {"id": "1", "refused": False, "tool": None, "latency_ms": 0},
        {"id": "2"},
    ], [])
    assert report["predictions"] == 2
    assert report["prediction_coverage"] == .666667
    assert report["tool_scored_cases"] == 1
    assert report["refusal_scored_cases"] == 1
    assert report["latency_scored_cases"] == 1
    assert report["citation_scored_count"] == 0
    assert report["refusal_decision_accuracy"] == 1
    assert report["latency_p50_ms"] == 0
    assert report["citation_id_validity"] is None
    assert report["failures"] == [{"id": "3", "reason": "missing_prediction"}]
