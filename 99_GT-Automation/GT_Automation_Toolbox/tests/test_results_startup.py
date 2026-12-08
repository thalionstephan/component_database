"""Write Results must put gtsuite.jar on sys.path itself before importing gtisoft."""
import sys

import pytest


class _Sentinel(Exception):
    pass


def test_run_pipeline_bootstraps_the_vendor_path(tmp_path, monkeypatch):
    # A directory named gtsuite.jar stands in for the jar as a path entry.
    pkg = tmp_path / "v2026" / "GTsuite" / "ext" / "gtsuite.jar" / "gtisoft" / "core"
    pkg.mkdir(parents=True)
    (pkg.parent / "__init__.py").write_text("")
    (pkg / "__init__.py").write_text("")
    (pkg / "application.py").write_text(
        "class Application:\n"
        "    @staticmethod\n"
        "    def get_instance(**kw):\n"
        "        raise RuntimeError('reached the vendor import')\n"
    )

    monkeypatch.setenv("GTIHOME", str(tmp_path))
    # Drop any real vendor jar an earlier test appended, so only ours can win.
    monkeypatch.setattr(sys, "path", [p for p in sys.path if "gtsuite.jar" not in p])
    for name in ("gtisoft", "gtisoft.core", "gtisoft.core.application"):
        monkeypatch.delitem(sys.modules, name, raising=False)

    import write_results.Pipeline.orchestrator as orch
    monkeypatch.setattr(orch, "SummaryWriter", lambda *a, **k: None)

    with pytest.raises(RuntimeError, match="reached the vendor import"):
        orch.run_pipeline(backend="gtpost")

    for name in ("gtisoft", "gtisoft.core", "gtisoft.core.application"):
        sys.modules.pop(name, None)


def test_run_pipeline_names_the_missing_gtihome(monkeypatch):
    monkeypatch.delenv("GTIHOME", raising=False)
    import write_results.Pipeline.orchestrator as orch
    monkeypatch.setattr(orch, "SummaryWriter", lambda *a, **k: None)

    with pytest.raises(EnvironmentError, match="GTIHOME"):
        orch.run_pipeline(backend="gtpost")
