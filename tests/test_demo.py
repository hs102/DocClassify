"""The demo in examples/, without asking a model."""
import sys
from pathlib import Path

import pytest

from docclassify.files import Document
from docclassify.models import FREE_MODELS, Answer, ModelError
from docclassify.store import Store

sys.path.insert(0, str(Path(__file__).parent.parent / "examples"))
import demo  # noqa: E402


def test_the_demo_is_filled(tmp_path, quick_passwords):
    path = tmp_path / "demo.db"
    store = Store(path)
    key = store.authenticate(demo.seed(store, path))
    types = store.document_types(key.org_id)
    import widget_portal
    assert {kind for _, kind, _ in widget_portal.DOCUMENTS} <= {k for k, t in types.items() if not t.shadow}
    assert store.login_details(demo.EMAIL) and store.checks_this_month(key.org_id) < store.limits(key.org_id)[2]
    store.close()


class Models:
    def __init__(self, status):
        self.status, self.asked = status, []

    def ask(self, model, document, questions):
        self.asked.append(model)
        if len(self.asked) == 1:
            raise ModelError("busy", self.status)
        return Answer({}, 0.1, 0.0)


def test_the_second_free_model_steps_in_only_over_the_limit():
    client = demo.FreeClient("key")
    client._client = Models(429)
    client.ask(FREE_MODELS[0], Document(text="x"), {})
    assert client._client.asked == list(FREE_MODELS)
    client._client = Models(401)
    with pytest.raises(ModelError):
        client.ask(FREE_MODELS[0], Document(text="x"), {})
