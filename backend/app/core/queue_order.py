"""Which waiting job a free worker takes first (Parth — US-45, NFR-02, ADR-73).

Celery's Redis transport asks the queues in turn. With an import's analysis waiting, a suggestion
somebody looks at the screen for stood behind it. Here the queues have a fixed order instead: a job
further down the list starts when nothing above it waits. The upper queues hold short work, and as
much of it as people ask for, so the lower ones are delayed, never starved.

Kombu's own "priority" order does not do this: it gets the queue names from a set, in any order.
"""

from collections.abc import Iterable

QUICK_FIRST = (
    "celery",  # alerts to other apps, delivering and cleaning up; seconds
    "suggestions",  # somebody has the page open
    "documents",  # reading an upload
    "analysis",  # minutes to hours after an import
)


class QuickFirst:
    """The interface of ``kombu.utils.scheduling.round_robin_cycle``."""

    def __init__(self, it: Iterable[str] | None = None) -> None:
        self.items: list[str] = list(it or ())

    def update(self, it: Iterable[str]) -> None:
        self.items = sorted(it, key=self._place)

    def consume(self, n: int) -> list[str]:
        return self.items[:n]

    def rotate(self, last_used: str) -> str:
        return last_used

    @staticmethod
    def _place(name: str) -> tuple[int, str]:
        known = QUICK_FIRST.index(name) if name in QUICK_FIRST else len(QUICK_FIRST)
        return known, name
