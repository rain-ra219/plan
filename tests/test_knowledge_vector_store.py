from __future__ import annotations

from tools.knowledge_base import vector_store


def test_list_document_chunks_scrolls_and_restores_original_order(monkeypatch):
    requests = []
    responses = iter(
        [
            (
                200,
                {
                    "result": {
                        "points": [
                            {"payload": {"chunk_index": 2, "page": 2, "text": "第三段"}},
                            {"payload": {"chunk_index": 0, "page": 1, "text": "第一段"}},
                        ],
                        "next_page_offset": "cursor-1",
                    }
                },
            ),
            (
                200,
                {
                    "result": {
                        "points": [
                            {"payload": {"chunk_index": 1, "page": 1, "text": "第二段"}}
                        ],
                        "next_page_offset": None,
                    }
                },
            ),
        ]
    )

    def fake_request(base_url, method, path, payload=None, **kwargs):
        requests.append(payload)
        return next(responses)

    monkeypatch.setattr(vector_store, "request_json", fake_request)

    chunks = vector_store.list_document_chunks(
        "http://qdrant:6333",
        "kb_collection",
        "doc_1",
    )

    assert [item["chunk_index"] for item in chunks] == [0, 1, 2]
    assert chunks[0]["character_count"] == 3
    assert requests[0]["with_vector"] is False
    assert requests[1]["offset"] == "cursor-1"
