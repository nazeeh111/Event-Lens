import numpy as np

from eventlens.models import Models
from eventlens.rules import unpack_vector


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
