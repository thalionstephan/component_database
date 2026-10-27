"""
connectToSW(): attach to a running SolidWorks, else launch the chosen exe.

win32com and subprocess are faked - no SolidWorks is touched.
"""
import pythoncom
import pytest


@pytest.fixture
def bm():
    import piping_creation.core.BuildGTModelFromSolidWorks as module
    return module


def _patch_com(monkeypatch, bm, attach_results):
    """GetActiveObject yields `attach_results` in turn; an exception = not running."""
    results = iter(attach_results)

    def get_active_object(prog_id):
        assert prog_id == "SLDWORKS.Application"
        result = next(results)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(bm.win32com.client, "GetActiveObject", get_active_object)
    monkeypatch.setattr(bm.time, "sleep", lambda s: None)


NOT_RUNNING = pythoncom.com_error(-2147221021, "Operation unavailable", None, None)


class TestConnectToSW:

    def test_attaches_to_a_running_instance_without_launching(self, bm, monkeypatch):
        sw = object()
        _patch_com(monkeypatch, bm, [sw])
        launched = []
        monkeypatch.setattr(bm.sb, "Popen", lambda args: launched.append(args))

        assert bm.connectToSW(r"C:\sw\SLDWORKS.exe") is sw
        assert launched == []

    def test_launches_the_chosen_exe_and_attaches_once_it_is_up(self, bm, monkeypatch):
        sw = object()
        _patch_com(monkeypatch, bm, [NOT_RUNNING, NOT_RUNNING, sw])
        launched = []
        monkeypatch.setattr(bm.sb, "Popen", lambda args: launched.append(args))

        assert bm.connectToSW(r"C:\sw\SLDWORKS.exe") is sw
        assert launched == [[r"C:\sw\SLDWORKS.exe"]]

    def test_times_out_when_solidworks_never_appears(self, bm, monkeypatch):
        _patch_com(monkeypatch, bm, iter(lambda: NOT_RUNNING, None))
        monkeypatch.setattr(bm.sb, "Popen", lambda args: None)
        clock = iter(range(0, 1000, 10))
        monkeypatch.setattr(bm.time, "time", lambda: next(clock))

        with pytest.raises(RuntimeError, match="did not start"):
            bm.connectToSW(r"C:\sw\SLDWORKS.exe", timeout=30)

    def test_without_an_exe_it_falls_back_to_the_registered_com_server(self, bm, monkeypatch):
        sw = object()
        _patch_com(monkeypatch, bm, [NOT_RUNNING])
        monkeypatch.setattr(bm.win32com.client, "Dispatch", lambda prog_id: sw)

        assert bm.connectToSW() is sw


class TestComErrors:

    def test_other_com_failures_are_not_mistaken_for_no_instance(self, bm, monkeypatch):
        # CO_E_NOTINITIALIZED on a worker thread used to read as "not running",
        # which launched a second SolidWorks and polled until the timeout.
        not_initialized = pythoncom.com_error(-2147221008, "CoInitialize not called", None, None)
        _patch_com(monkeypatch, bm, [not_initialized])
        launched = []
        monkeypatch.setattr(bm.sb, "Popen", lambda args: launched.append(args))

        with pytest.raises(pythoncom.com_error):
            bm.connectToSW(r"C:\sw\SLDWORKS.exe")
        assert launched == []

    def test_a_fresh_thread_can_look_up_solidworks_once_com_is_initialised(self, bm):
        # Real COM: the lookup must reach the ROT rather than fail with
        # CO_E_NOTINITIALIZED. Without SolidWorks installed the ROT reports an
        # invalid class string instead, which is fine here.
        import threading
        out = []

        def worker():
            pythoncom.CoInitialize()
            try:
                out.append(bm._attachToRunningSW())
            except Exception as e:  # noqa: BLE001
                out.append(e)
            finally:
                pythoncom.CoUninitialize()

        t = threading.Thread(target=worker)
        t.start()
        t.join()
        CO_E_NOTINITIALIZED = -2147221008
        assert len(out) == 1
        if isinstance(out[0], pythoncom.com_error):
            assert out[0].args[0] != CO_E_NOTINITIALIZED
        else:
            assert not isinstance(out[0], Exception)
