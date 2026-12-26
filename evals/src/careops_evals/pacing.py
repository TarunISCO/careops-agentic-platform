import asyncio
import time

from careops_evals.settings import get_settings


class Pacer:
    """Enforces a minimum gap between LLM-bound calls (agent runs and judge calls) so a local GPU is
    never hit back-to-back. Shared process-wide: the SUT and the judge usually share one Ollama."""

    def __init__(self, min_gap_s: float) -> None:
        self.min_gap_s = min_gap_s
        self._last_done: float | None = None

    def remaining(self) -> float:
        if self._last_done is None:
            return 0.0
        return max(0.0, self.min_gap_s - (time.monotonic() - self._last_done))

    def wait(self) -> None:
        if (r := self.remaining()) > 0:
            time.sleep(r)

    async def a_wait(self) -> None:
        if (r := self.remaining()) > 0:
            await asyncio.sleep(r)

    def done(self) -> None:
        self._last_done = time.monotonic()


_pacer: Pacer | None = None


def configure(min_gap_s: float) -> None:
    global _pacer
    _pacer = Pacer(min_gap_s)


def pacer() -> Pacer:
    global _pacer
    if _pacer is None:
        _pacer = Pacer(get_settings().pace_seconds)
    return _pacer
