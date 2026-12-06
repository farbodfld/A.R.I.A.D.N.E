"""Fake Anthropic SDK (copied from phd-assistant tests/test_llm.py FakeMessages, extended)."""
from types import SimpleNamespace


class FakeMessages:
    def __init__(self, parsed=None, text="hello"):
        self.calls = []
        self.parsed = parsed          # callable(output_format, kwargs) -> object, or None
        self.text = text

    def _resp(self, **extra):
        usage = SimpleNamespace(input_tokens=1000, output_tokens=200,
                                cache_read_input_tokens=5000, cache_creation_input_tokens=0)
        return SimpleNamespace(usage=usage, content=[SimpleNamespace(type="text", text=self.text)],
                               stop_reason="end_turn", **extra)

    def create(self, **kw):
        self.calls.append(("create", kw))
        return self._resp()

    def parse(self, **kw):
        self.calls.append(("parse", kw))
        out = self.parsed(kw["output_format"], kw) if self.parsed else kw["output_format"](category="positive")
        return self._resp(parsed_output=out)


def fake_sdk(**kw):
    msgs = FakeMessages(**kw)
    return SimpleNamespace(messages=msgs), msgs


class FakeLLM:
    """Returns queued outputs per task; records calls. (Copied from phd-assistant tests/fakes.py.)"""
    def __init__(self, outputs: dict):
        self.outputs = {k: list(v) for k, v in outputs.items()}
        self.calls = []

    def complete(self, task, prompt, *, context=(), instructions=None, output=None):
        self.calls.append((task, prompt))
        return self.outputs[task].pop(0)
