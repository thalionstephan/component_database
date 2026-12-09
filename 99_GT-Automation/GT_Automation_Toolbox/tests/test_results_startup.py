"""Write Results loads gtsuite.jar through the shared loader (gt_version) before importing gtisoft."""
import sys

import pytest


class _Sentinel(Exception):
    pass


@pytest.mark.parametrize("version", ["v2026", "v2027"])
def test_run_pipeline_bootstraps_the_vendor_path(tmp_path, monkeypatch, version):
    # A directory named gtsuite.jar stands in for the jar as a path entry. The version
    # folder is the `gt_version` setting, never a hardcoded one.
    pkg = tmp_path / version / "GTsuite" / "ext" / "gtsuite.jar" / "gtisoft" / "core"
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
    import toolbox.gt_session as gs
    monkeypatch.setattr(gs, "_default_version", lambda: version)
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
