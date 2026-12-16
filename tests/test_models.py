import json
import os
import sys
from types import SimpleNamespace

import numpy as np

from eventlens.models import TOKENIZER_SHA, Models, installed, local_runtime, needed
from eventlens.rules import unpack_vector


def test_preimport_offline_controls(monkeypatch):
    assert all(
        os.environ[k] == "1"
        for k in ("ORT_DISABLE_TELEMETRY", "HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK")
    )
    calls = []
    module = SimpleNamespace(disable_telemetry_events=lambda: calls.append("off"))
    monkeypatch.setitem(sys.modules, "onnxruntime", module)
    assert local_runtime() is module
    assert calls == ["off"]


def test_prior_tokenizer_is_recognized_without_setup(tmp_path):
    for name in needed("scene"):
        (tmp_path / name).touch()
    marker = dict(version="fc03ad091786ca3a", files={"tokenizer.json": TOKENIZER_SHA})
    receipt = tmp_path / "scene.json"
    receipt.write_text(json.dumps(marker))
    assert installed("scene", tmp_path)
    marker["files"]["tokenizer.json"] = "mismatch"
    receipt.write_text(json.dumps(marker))
    assert not installed("scene", tmp_path)


def test_clip_length_and_eos():
    seen = {}

    class Tokens:
        def encode(self, text):
            class Token:
                ids = [49406] + [42] * 120 + [49407]

            return Token()

    class Net:
        def get_inputs(self):
            class Param:
                name = "input_ids"

            return [Param()]

        def run(self, _, inputs):
            seen.update(inputs)
            return [np.array([[1.0, 0.5]], dtype=np.float32)]

    m = Models([])
    m.nets.update(tokens=Tokens(), text_clip=Net())
    assert unpack_vector(m.text_vector("long")).tolist() == [1.0, 0.5]
    assert seen["input_ids"].shape == (1, 77)
    assert seen["input_ids"][0, -1] == 49407
