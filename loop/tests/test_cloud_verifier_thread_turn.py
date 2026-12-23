"""`thread_turn` sends a model only when one is set: the Codex Cloud endpoint refuses a null and a
`collaborationMode` without a model, so with none set the thread's own default runs the turn (#3815)."""

from __future__ import annotations

from test_cloud_verifier import cv


class FakeRpc:
    def __init__(self) -> None:
        self.sent: dict = {}
        self.notes: list = []

    def call(self, method: str, params: dict) -> dict:
        if method == "turn/addUserMessage":
            self.sent = params
        return {"data": []}

    def until(self, method: str, timeout: float) -> dict:
        return {"params": {"turn": {"status": "completed"}}}


def nulls(value) -> bool:
    if isinstance(value, dict):
        return any(nulls(v) for v in value.values())
    if isinstance(value, list):
        return any(nulls(v) for v in value)
    return value is None


def test_a_turn_with_no_model_sends_no_null() -> None:
    rpc = FakeRpc()
    cv.thread_turn(rpc, "thr", "brief", None, None, 1)
    assert rpc.sent["threadId"] == "thr"
    assert not nulls(rpc.sent)
    assert "model" not in rpc.sent and "collaborationMode" not in rpc.sent


def test_a_turn_with_a_model_sends_it_and_its_effort() -> None:
    rpc = FakeRpc()
    cv.thread_turn(rpc, "thr", "brief", "m1", "high", 1)
    assert rpc.sent["model"] == "m1"
    assert rpc.sent["collaborationMode"]["settings"] == {"model": "m1", "reasoning_effort": "high"}
    cv.thread_turn(rpc, "thr", "brief", "m1", None, 1)
    assert rpc.sent["collaborationMode"]["settings"] == {"model": "m1"}
