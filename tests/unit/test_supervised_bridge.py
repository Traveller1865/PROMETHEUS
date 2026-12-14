"""Supervised relay provider (Directive 004B): file protocol, attribution, timeout, routing."""

import json
import threading
import time

import pytest

from prometheus.models import ModelError, ModelRequest, provider_from_spec
from prometheus.models import supervised
from prometheus.models.supervised import SupervisedProvider


def _req(purpose="understand"):
    return ModelRequest(purpose=purpose, system="sys", prompt="do x", json_schema={"type": "object"})


def _respond_when_ready(bridge, content, responder="test-responder"):
    for _ in range(200):
        items = supervised.pending(bridge)
        if items:
            supervised.answer(bridge, items[0]["id"], content, responder)
            return
        time.sleep(0.02)


def test_roundtrip_records_responder_and_archives(tmp_path):
    p = SupervisedProvider(bridge_dir=tmp_path, timeout=10, poll_seconds=0.01)
    t = threading.Thread(target=_respond_when_ready, args=(tmp_path, '{"a": 1}'))
    t.start()
    resp = p.generate(_req())
    t.join()
    assert json.loads(resp.content) == {"a": 1}
    assert resp.usage.provider == "supervised" and resp.usage.model == "test-responder"
    assert not list((tmp_path / "requests").glob("*.json"))
    archived = sorted(p.name for p in (tmp_path / "archive").iterdir())
    assert len(archived) == 2 and archived[0].endswith(".request.json")


def test_request_carries_prompt_and_schema(tmp_path):
    p = SupervisedProvider(bridge_dir=tmp_path, timeout=10, poll_seconds=0.01)
    seen = {}

    def responder():
        for _ in range(200):
            items = supervised.pending(tmp_path)
            if items:
                seen.update(supervised.show(tmp_path, items[0]["id"]))
                supervised.answer(tmp_path, items[0]["id"], "{}", "r")
                return
            time.sleep(0.02)
    t = threading.Thread(target=responder)
    t.start()
    p.generate(_req("plan"))
    t.join()
    assert seen["purpose"] == "plan" and seen["prompt"] == "do x" and seen["json_schema"] == {"type": "object"}


def test_timeout_is_a_model_error(tmp_path):
    p = SupervisedProvider(bridge_dir=tmp_path, timeout=0.1, poll_seconds=0.01)
    with pytest.raises(ModelError) as exc:
        p.generate(_req())
    assert exc.value.kind == "timeout"


def test_answer_rejects_non_json_and_anonymous(tmp_path):
    (tmp_path / "requests").mkdir()
    (tmp_path / "requests" / "x.json").write_text("{}")
    with pytest.raises(ValueError):
        supervised.answer(tmp_path, "x", "not json", "r")
    with pytest.raises(ValueError):
        supervised.answer(tmp_path, "x", "{}", "  ")
    with pytest.raises(FileNotFoundError):
        supervised.answer(tmp_path, "missing", "{}", "r")


def test_routing_spec(tmp_path):
    p = provider_from_spec({"provider": "supervised", "model": "operator", "bridge_dir": str(tmp_path)})
    assert isinstance(p, SupervisedProvider) and p.bridge == tmp_path
