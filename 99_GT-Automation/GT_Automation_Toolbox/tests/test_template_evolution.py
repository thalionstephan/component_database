"""toolbox.gt_session.open_template: older templates are opened evolved, other errors pass through."""
import pytest

from toolbox.gt_session import open_template

EVOLUTION_MESSAGE = ("Could not open document with file name 'CV_Template-GTC.gtc'. This document "
                     "is from an older version of GT-ISE and requires evolution.")


class FakeDocuments:
    def __init__(self, first_error=None):
        self.first_error = first_error
        self.calls = []

    def open_document(self, path, *args):
        self.calls.append((path, args))
        if self.first_error is not None and len(self.calls) == 1:
            raise self.first_error
        return f"doc:{path}"


class FakeApp:
    def __init__(self, documents):
        self.documents = documents


def test_current_template_opens_once_without_evolution():
    docs = FakeDocuments()
    assert open_template(FakeApp(docs), "T.gtc", log=lambda m: None) == "doc:T.gtc"
    assert docs.calls == [("T.gtc", ())]


def test_older_template_is_reopened_evolved_rec_without_rename():
    docs = FakeDocuments(RuntimeError(EVOLUTION_MESSAGE))
    messages = []
    assert open_template(FakeApp(docs), "T.gtc", log=messages.append) == "doc:T.gtc"
    assert docs.calls == [("T.gtc", ()), ("T.gtc", ("rec", False))]
    assert any("older GT-SUITE version" in m for m in messages)


def test_other_open_error_is_raised_unchanged():
    docs = FakeDocuments(RuntimeError("File not found: T.gtc"))
    with pytest.raises(RuntimeError, match="File not found"):
        open_template(FakeApp(docs), "T.gtc", log=lambda m: None)
    assert len(docs.calls) == 1


def test_failure_of_the_evolved_open_propagates():
    class AlwaysEvolve(FakeDocuments):
        def open_document(self, path, *args):
            self.calls.append((path, args))
            raise RuntimeError(EVOLUTION_MESSAGE if not args else "evolution failed")

    docs = AlwaysEvolve()
    with pytest.raises(RuntimeError, match="evolution failed"):
        open_template(FakeApp(docs), "T.gtc", log=lambda m: None)
