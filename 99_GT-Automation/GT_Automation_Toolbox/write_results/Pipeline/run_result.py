"""
Outcome contract of a Write Results run (register WP-1).

A run ends in one of four results. Which of them the caller sees, and how:

    successful  every requested item in every category was written or skipped by
                design, nothing failed, the counts reconcile, no error was recorded
    partial     the run reached its end, but at least one item failed, the counts
                do not reconcile, or a secondary error was recorded
    failed      the run aborted, including a failure before any document was opened
    cancelled   the user cancelled

    successful, partial   `run_pipeline()` RETURNS a `RunResult`.
    failed, cancelled     `run_pipeline()` RAISES the original exception, unchanged
                          in type and message, as every caller already expects. The
                          full `RunResult`, including any secondary reporting errors,
                          is attached to it as `exc.run_result` and has been written
                          to the summary file first.

Counts are kept per category, and for each one
    requested = written + skipped + failed + unprocessed.
`unprocessed` is nonzero only when a run stopped early (failed or cancelled): the
items it never got to. A category that does not add up is reported, not hidden.

Artifact paths on a `RunResult` are the files that were actually produced, or
None. A path that was only planned is never returned.
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional

SUCCESSFUL = "successful"
PARTIAL = "partial"
FAILED = "failed"
CANCELLED = "cancelled"


@dataclass
class Counts:
    requested: int = 0
    written: int = 0
    skipped: int = 0
    failed: int = 0
    unprocessed: int = 0

    @property
    def accounted(self) -> int:
        return self.written + self.skipped + self.failed + self.unprocessed

    @property
    def reconciles(self) -> bool:
        return self.requested == self.accounted

    def close_out(self) -> None:
        """A run stopped early: whatever was requested and not handled is unprocessed."""
        self.unprocessed = max(0, self.requested - (self.written + self.skipped + self.failed))

    def as_dict(self) -> Dict[str, int]:
        return {"requested": self.requested, "written": self.written,
                "skipped": self.skipped, "failed": self.failed,
                "unprocessed": self.unprocessed}


CATEGORIES = ("components", "pipes", "time_series")


@dataclass
class RunResult:
    status: str
    components: Counts = field(default_factory=Counts)
    pipes: Counts = field(default_factory=Counts)
    time_series: Counts = field(default_factory=Counts)
    errors: List[str] = field(default_factory=list)
    summary_json: Optional[str] = None
    failed_xlsx: Optional[str] = None

    def counts(self) -> Dict[str, Counts]:
        return {name: getattr(self, name) for name in CATEGORIES}

    def as_summary_fields(self) -> Dict[str, object]:
        return {
            "status": self.status,
            "counts": {name: c.as_dict() for name, c in self.counts().items()},
            "errors": list(self.errors),
        }


def reconciliation_errors(counts: Dict[str, Counts]) -> List[str]:
    """One message per category whose counts do not add up."""
    return [
        f"counts do not reconcile for {name}: requested {c.requested} but "
        f"written {c.written} + skipped {c.skipped} + failed {c.failed} + "
        f"unprocessed {c.unprocessed} = {c.accounted}"
        for name, c in counts.items() if not c.reconciles
    ]


def classify(counts: Dict[str, Counts], errors: List[str]) -> str:
    """The result of a run that reached its end."""
    if errors or any(c.failed for c in counts.values()):
        return PARTIAL
    return SUCCESSFUL
