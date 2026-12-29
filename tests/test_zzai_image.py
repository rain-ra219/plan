import io
import json
import urllib.error
from unittest.mock import Mock

import pytest

from tools.image_generate import service, zzai


CONFIG = {
    "providerMode": "images",
    "baseUrl": zzai.ENDPOINT,
    "apiKey": "test-value",
    "model": zzai.MODEL,
}
PROMPT = "A blue ceramic teapot on a white table, studio lighting"


@pytest.mark.parametrize(
    "base",
    [
        zzai.ENDPOINT,
        zzai.ORIGIN,
        zzai.ORIGIN + "/v1/",
        zzai.ORIGIN + "/v1/images/generations",
    ],
)
def test_legacy_zzai_config(monkeypatch, tmp_path, base):
    results = iter(
        [
            {"task_id": "task_001", "status": "queued"},
            {"data": {"status": "IN_PROGRESS"}},
            {
                "data": {
                    "status": "SUCCESS",
                    "result_url": "https://cdn.example/test.png",
                }
            },
        ]
    )
    requests = []

    def send(req, timeout):
        requests.append(req)
        return io.BytesIO(json.dumps(next(results)).encode())

    monkeypatch.setattr(
        zzai.urllib.request.OpenerDirector,
        "open",
        lambda self, req, timeout: send(req, timeout),
    )
    monkeypatch.setattr(zzai.time, "sleep", lambda _: None)
    monkeypatch.setattr(service.db, "STORAGE_DIR", tmp_path)
    image = b"\x89PNG\r\n\x1a\nmock"
    download = Mock(return_value=image)
    monkeypatch.setattr(zzai, "download_image", download)
    result = service.generate_image(PROMPT, config={**CONFIG, "baseUrl": base})
    assert [r.get_method() for r in requests] == ["POST", "GET", "GET"]
    assert [r.full_url for r in requests] == [zzai.ENDPOINT] + [
        zzai.ENDPOINT + "/task_001"
    ] * 2
    assert all(r.get_header("User-agent") == "PlanAI/1.0" for r in requests)
    assert all(r.get_header("Authorization") == "Bearer test-value" for r in requests)
    assert json.loads(requests[0].data) == {
        "model": "zhenzhen-image-g-v2.6-lowprice",
        "prompt": PROMPT,
        "size": "1:1",
        "resolution": "2k",
        "quality": "auto",
        "n": 1,
    }
    download.assert_called_once_with("https://cdn.example/test.png")
    assert result["source"] == "api"
    assert (tmp_path / result["path"]).read_bytes() == image


@pytest.mark.parametrize("status", ["FAILURE", "CANCELLED", "SUCCESS"])
def test_no_resubmit(monkeypatch, status):
    request = Mock(side_effect=[{"id": "task_002"}, {"data": {"status": status}}])
    monkeypatch.setattr(zzai, "request_json", request)
    with pytest.raises(service.ImageGenerateError, match="task_002"):
        service.generate_image(
            PROMPT,
            config={**CONFIG, "providerMode": "zzai"},
            reference_images=["https://example.com/a.png"],
        )
    assert request.call_count == 2
    assert request.call_args_list[0].args[2]["images"] == ["https://example.com/a.png"]


def test_1010(monkeypatch):
    opener = Mock()
    opener.open.side_effect = urllib.error.HTTPError(
        zzai.ENDPOINT,
        403,
        "Denied",
        {},
        io.BytesIO(b'{"error_code":1010,"detail":"test-value"}'),
    )
    monkeypatch.setattr(zzai.urllib.request, "build_opener", lambda *args: opener)
    with pytest.raises(service.ImageGenerateError, match="Cloudflare 1010") as err:
        service.generate_image(PROMPT, config=CONFIG)
    assert "test-value" not in str(err.value)
    assert opener.open.call_count == 1


def test_other_providers():
    assert service.provider_mode({}, "https://api.openai.com/v1") == "images"
    assert (
        service.provider_mode({}, "https://example.com/v1/chat/completions") == "chat"
    )
    assert service.provider_mode({}, "https://api.seedance.nz.example.com") == "images"
    assert (
        service.image_generation_endpoint("https://example.com/v1")
        == "https://example.com/v1/images/generations"
    )


@pytest.mark.parametrize("resolution", ["1k", "2k", "4k"])
def test_resolution_history(temp_db, resolution):
    from tools.product_main_image.workflow import create_product_task, list_product_tasks

    with temp_db.get_conn() as conn:
        task = create_product_task(conn, "coffee", main_image_resolution=resolution)
        conn.commit()
    with temp_db.get_conn() as conn:
        saved = next(t for t in list_product_tasks(conn) if t["id"] == task["id"])
        assert saved["main_image_resolution"] == resolution
