import base64
import io
import json
import subprocess
import sys

import httpx
import pytest
from PIL import Image

from arknights_ai import perception
from arknights_ai.demo import synthetic_pack, synthetic_state
from arknights_ai.jev import Gateway, build_request
from arknights_ai.recorder import Recorder
from arknights_ai.sidecar import RpcRequest, dispatch
from arknights_ai.strategy import generate_candidates


@pytest.mark.parametrize("theme,recruit_count", [("sample.alpha", 2), ("sample.beta", 1)])
def test_cli_demo_records_and_replays_three_decisions(tmp_path, theme, recruit_count):
    db = tmp_path / "run.sqlite3"
    base = [sys.executable, "-m", "arknights_ai.cli", "--db", str(db)]
    recorded = json.loads(subprocess.check_output([*base, "demo", "--theme", theme]))
    replay = json.loads(subprocess.check_output([*base, "export", recorded["run"]["run_id"]]))
    assert recorded == replay
    analyses = [e["payload"] for e in replay["events"] if e["type"] == "analysis"]
    assert [a["candidates"]["decision_kind"] for a in analyses] == [
        "route",
        "recruit",
        "collectible",
    ]
    assert [len(a["candidates"]["candidates"]) for a in analyses] == [2, recruit_count, 2]
    assert len([e for e in replay["events"] if e["type"] == "user_choice"]) == 3


def test_provider_usage_extensions_and_retry():
    pack = synthetic_pack()
    state = synthetic_state("recruit", "sample.test")
    request = build_request("jev-1.13-free", state, pack, generate_candidates(state, pack))
    result = Gateway("mock").evaluate(request).response.model_dump(mode="json")
    result["usage"] = {
        "input_tokens": 101,
        "output_tokens": 25,
        "opencode": {"provider": "test"},
        "cost": 0,
    }
    responses = iter(
        [httpx.Response(429, headers={"Retry-After": "0"}), httpx.Response(200, json=result)]
    )

    def respond(post):
        assert post.url.path == "/inference/systemone/v1/systemone"
        return next(responses)

    test_key = "fixture-only"
    run = Gateway("opencode", httpx.MockTransport(respond)).evaluate(request, test_key)
    assert run.error is None
    assert [attempt.outcome for attempt in run.attempts] == ["http_429", "ok"]
    assert run.response.usage.model_dump() == {"input_tokens": 101, "output_tokens": 25}
    assert test_key not in run.model_dump_json()


def test_screenshot_requires_review_before_recruitment(tmp_path, monkeypatch):
    image = tmp_path / "sample.png"
    Image.new("RGB", (800, 450)).save(image)
    monkeypatch.setattr(perception.shutil, "which", lambda _: "tesseract")
    row = [5, 1, 1, 1, 1, 1, 10, 10, 40, 10, 95, "Hope 4"]
    tsv = ("header" + chr(10) + chr(9).join(map(str, row)) + chr(10)).encode()
    monkeypatch.setattr(
        perception.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, 0, tsv)
    )
    recorder = Recorder(tmp_path / "run.sqlite3")
    pack = tmp_path / "theme.json"
    pack.write_text(synthetic_pack().model_dump_json(), encoding="utf-8")

    def call(method, **params):
        return dispatch(RpcRequest(protocol_version=1, method=method, params=params), recorder)

    draft = call("inspect_image", path=str(image), pack_path=str(pack))
    assert draft["size"] == [800, 450]
    assert draft["fields"]["hope"]["value"] == 4
    assert draft["fields"]["hope"]["provenance"] == "inferred"
    assert "preview" not in draft
    preview = call("inspect_image", path=str(image), include_preview=True)["preview"]
    assert preview.startswith("data:image/jpeg;base64,")
    with Image.open(
        io.BytesIO(base64.b64decode(preview.split(",", 1)[1], validate=True))
    ) as decoded:
        assert decoded.format == "JPEG"
        assert decoded.size == (800, 450)
    assert not recorder.list_runs()
    state = synthetic_state("recruit", "sample.test").model_dump(mode="json")
    hope = draft["fields"]["hope"]
    state["fields"]["hope"] = {
        "value": hope["value"],
        "provenance": hope["provenance"],
        "evidence_ref": "sample.ocr",
        "recognition_confidence": hope["confidence"],
    }
    call("import_state", state=state)
    before = call("analyze", snapshot_id=state["snapshot_id"], pack_path=str(pack))
    assert before["recommendation"]["status"] == "INSUFFICIENT_DATA"
    assert before["candidates"]["missing"] == ["hope"]
    assert not before["candidates"]["candidates"]
    assert before["model_run"] is None

    state["snapshot_id"] += ".reviewed"
    state["fields"]["hope"] = {
        "value": 3,
        "provenance": "observed",
        "evidence_ref": "sample.manual",
    }
    call("import_state", state=state)
    after = call("analyze", snapshot_id=state["snapshot_id"], pack_path=str(pack))
    assert after["recommendation"]["status"] == "NEEDS_REVIEW"
    assert len(after["candidates"]["candidates"]) == 2
    assert after["model_run"]["provider"] == "mock"
    alternative = after["recommendation"]["alternatives"][0]
    call(
        "record_choice",
        decision_id=after["recommendation"]["decision_id"],
        candidate_id=alternative,
    )
    history = call("history", run_id=state["run_id"])
    assert [event["payload"] for event in history["events"] if event["type"] == "analysis"] == [
        before,
        after,
    ]
    report = call("evaluate", run_id=state["run_id"])
    assert report["compared_decisions"] == 1
    assert report["observed_user_agreement"] == 0


def test_real_hud_layout_extracts_inferred_hope(tmp_path, monkeypatch):
    image = tmp_path / "hud.png"
    canvas = Image.new("RGB", (1602, 932), (30, 30, 30))
    pixels = canvas.load()
    for y in range(53, 84):
        for x in range(620, 749):
            pixels[x, y] = (255, 181, 0)
    canvas.save(image)
    calls = []

    def fake_ocr(part, language, psm, *, whitelist=None):
        calls.append((part.size, language, psm, whitelist))
        if psm == "11":
            return [], "ok"
        if psm == "7":
            return [
                perception.Recognition(text="希望", confidence=0.54, bounds=(0, 0, 162, 87))
            ], "ok"
        if psm == "10":
            return [perception.Recognition(text="8", confidence=0.0, bounds=(6, 33, 105, 87))], "ok"
        raise AssertionError(f"unexpected OCR mode: {psm}")

    monkeypatch.setattr(perception, "_run_ocr", fake_ocr)
    result = perception.inspect_image(image, None, "chi_sim")

    assert result["status"] == "ok"
    assert result["fields"]["hope"] == {
        "value": 8,
        "confidence": 0.0,
        "bounds": (751, 59, 784, 77),
        "provenance": "inferred",
    }
    assert calls[1][1:] == ("chi_sim", "7", None)
    assert calls[2][1:] == ("eng", "10", "0123456789")
