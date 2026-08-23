"""In-process job registry.

One job at a time, enforced with a lock. Playwright's sync API must run in the
thread that created it, so a job runs start-to-finish on one worker thread; SA's
rate limits and the 6-page-load budget argue against parallel runs anyway.
"""

import queue
import threading
import uuid

from ..pipeline import run_pipeline

# Pushed after the last real event so a reader knows the stream is finished.
DONE = {"phase": "done", "message": "Finished."}


class JobBusy(RuntimeError):
    """Raised when a job is already running."""


class Job:
    def __init__(self, ticker: str, force: bool):
        self.id = uuid.uuid4().hex
        self.ticker = ticker
        self.force = force
        self.events: queue.Queue = queue.Queue()
        self.finished = threading.Event()

    def emit(self, event: dict) -> None:
        self.events.put(event)

    def run(self) -> None:
        try:
            run_pipeline(self.ticker, force=self.force, on_event=self.emit)
        except Exception as exc:  # surfaced to the page as a typed error event
            self.emit({
                "phase": "error",
                "kind": type(exc).__name__,
                "message": str(exc) or type(exc).__name__,
            })
        finally:
            self.emit(DONE)
            self.finished.set()


class Registry:
    """Holds at most one running job."""

    def __init__(self):
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}
        self._current: Job | None = None

    def reset(self) -> None:
        with self._lock:
            self._jobs.clear()
            self._current = None

    def current(self) -> Job | None:
        with self._lock:
            return self._current

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def start(self, ticker: str, force: bool = False) -> Job:
        with self._lock:
            if self._current is not None and not self._current.finished.is_set():
                raise JobBusy(
                    f"A run for {self._current.ticker} is already in progress. "
                    "One at a time — Seeking Alpha's rate limits and the "
                    "per-run page budget both depend on it."
                )
            job = Job(ticker, force)
            self._jobs[job.id] = job
            self._current = job

        threading.Thread(target=job.run, name=f"job-{job.id[:8]}", daemon=True).start()
        return job


REGISTRY = Registry()
