"""gui_runner switches redirected output to UTF-8 so pipeline prints cannot abort a run."""
import io

import gui_runner


def test_cp1252_stream_accepts_arrow_after_switch():
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252")
    gui_runner.use_utf8_output([stream])

    stream.write("[RUN] CV → Gestra Δp")
    stream.flush()

    assert raw.getvalue() == "[RUN] CV → Gestra Δp".encode("utf-8")


def test_missing_stream_is_skipped():
    # pythonw.exe has no console: sys.stdout is None there.
    gui_runner.use_utf8_output([None])
