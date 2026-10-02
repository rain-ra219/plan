import importlib.util
from pathlib import Path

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
