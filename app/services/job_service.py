"""Background job service with idempotency, retries, and status persistence."""

from __future__ import annotations

import gc
import logging
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable

from app.repositories import RepositoryRegistry

logger = logging.getLogger("placemind.jobs")


class BackgroundJobService:
    """Runs async jobs in a managed worker pool with DB status tracking."""

    def __init__(self, repos: RepositoryRegistry, max_workers: int = 2) -> None:
        self.repos = repos
        self.executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="placemind-worker"
        )
        self.futures: dict[str, Future] = {}

    def submit(
        self,
        college_id: str,
        *,
        job_type: str,
        payload: dict[str, Any],
        handler: Callable[[], dict[str, Any]],
        created_by: str | None = None,
        idempotency_key: str = "",
        run_sync: bool = False,
        max_retries: int = 2,
    ) -> dict[str, Any]:
        """Enqueue or synchronously execute a tracked background job."""
        if idempotency_key:
            existing = self.repos.jobs.find_one(
                college_id,
                {"job_type": job_type, "idempotency_key": idempotency_key},
            )
            if existing and existing.get("status") in {"queued", "running", "completed"}:
                return existing

        job = self.repos.jobs.create(
            college_id,
            {
                "job_type": job_type,
                "status": "queued",
                "payload": payload,
                "result": {},
                "error_message": "",
                "idempotency_key": idempotency_key,
                "attempts": 0,
                "created_by": created_by,
            },
        )
        job_id = job["id"]

        def _runner() -> dict[str, Any]:
            attempts = 0
            last_err = ""
            while attempts <= max_retries:
                attempts += 1
                self.repos.jobs.update_by_id(
                    college_id, job_id, {"status": "running", "attempts": attempts}
                )
                try:
                    result = handler()
                    self.repos.jobs.update_by_id(
                        college_id,
                        job_id,
                        {"status": "completed", "result": result, "error_message": ""},
                    )
                    return result
                except Exception as exc:
                    last_err = str(exc)
                    logger.warning(
                        "Background job %s (%s) attempt %d failed: %s",
                        job_id,
                        job_type,
                        attempts,
                        last_err,
                    )
            self.repos.jobs.update_by_id(
                college_id,
                job_id,
                {"status": "failed", "error_message": last_err},
            )
            gc.collect()
            return {"error": last_err}

        def _wrapped_runner() -> dict[str, Any]:
            try:
                return _runner()
            finally:
                gc.collect()

        if run_sync:
            _wrapped_runner()
            return self.repos.jobs.get(college_id, job_id) or job

        self.futures[job_id] = self.executor.submit(_wrapped_runner)
        return job
