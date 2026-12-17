import enum
from datetime import UTC, datetime, timedelta
from typing import Literal, TypedDict, cast
from uuid import UUID, uuid4

from sqlalchemy import and_, func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, desc, select, update
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.logging import get_logger
from app.models.carbon_report import CarbonReport, CarbonReportModule
from app.models.data_ingestion import (
    TERMINAL_PIPELINE_STATUSES,
    DataIngestionJob,
    EntityType,
    IngestionMethod,
    IngestionResult,
    IngestionState,
    Pipeline,
    PipelineStatus,
    TargetType,
)
from app.models.user import UserProvider
from app.utils.datetime_utc import as_utc
from app.utils.factor_year import effective_factor_year_col
from app.utils.sql_like import escape_like

logger = get_logger(__name__)


def stale_job_cutoff(stale_timeout_minutes: int) -> datetime:
    """The instant before which an unrefreshed lock heartbeat counts as stale."""
    return datetime.now(UTC) - timedelta(minutes=stale_timeout_minutes)


def stale_running_clause(cutoff: datetime):
    """SQL predicate for a stuck job: RUNNING with a heartbeat older than cutoff.

    Single source of truth for "stuck" — the auto-recovery sweep, the manual
    ``recover_job`` gate, and the ops-console stale badge (``is_job_stale``)
    all derive from here so they can never disagree on when Recover works.
    """
    return and_(
        col(DataIngestionJob.state) == IngestionState.RUNNING,
        or_(
            col(DataIngestionJob.locked_at).is_(None),
            col(DataIngestionJob.locked_at) < cutoff,
        ),
    )


def is_job_stale(job: DataIngestionJob, cutoff: datetime) -> bool:
    """Python twin of ``stale_running_clause`` for already-loaded rows.

    Used by the ops-console listing to derive the stale badge without a
    second query. ``test_stale_predicate_parity`` locks the two together.
    """
    if job.state != IngestionState.RUNNING:
        return False
    if job.locked_at is None:
        return True
    return as_utc(job.locked_at) < cutoff


class _ClaimUnavailable(Exception):
    """Internal sentinel — Step 2 of claim_job matched no row.

    Raised inside ``begin_nested()`` to trigger SAVEPOINT rollback so Step 1's
    demote is undone without disturbing the outer transaction.
    """


class DataIngestionRepository:
    """Repository for DataIngestionJob database operations."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_ingestion_job(
        self,
        data: DataIngestionJob,
    ) -> DataIngestionJob:
        job = DataIngestionJob.model_validate(data)
        self.session.add(job)
        await self.session.flush()
        await self.session.refresh(job)
        return job

    def sanitize_for_json(self, obj):
        if isinstance(obj, dict):
            return {
                k: self.sanitize_for_json(v)
                for k, v in obj.items()
                if not (
                    isinstance(k, str)
                    and (k.startswith("_") or k == "_sa_instance_state")
                )
            }
        elif isinstance(obj, list):
            return [self.sanitize_for_json(i) for i in obj]
        elif isinstance(obj, enum.Enum):
            return obj.value
        else:
            return obj

    async def update_ingestion_job(
        self,
        job_id: int,
        status_message: str,
        metadata: dict,
        completed_at: datetime | None = None,
        state: IngestionState | None = None,
        result: IngestionResult | None = None,
    ) -> DataIngestionJob | None:
        """Update ingestion job's status_message, state, result, and metadata.

        ``state == FINISHED`` also auto-stamps the top-level ``finished_at``
        column when it is still NULL (see the ``state`` arg below).

        Args:
            job_id: Job ID to update
            status_message: Status message
            metadata: Metadata to merge
            completed_at: Optional completed timestamp written into ``meta``
                (legacy JSON field; pre-dates the ``finished_at`` column).
            state: New state value (optional, for new code).  When this
                transitions the row to ``FINISHED`` and ``finished_at`` is
                still NULL, the column is auto-stamped (idempotent — a
                later update keeps the original timestamp).
            result: New result value (optional, for new code)
        """
        stmt = select(DataIngestionJob).where(DataIngestionJob.id == job_id)
        exec_result = await self.session.execute(stmt)
        result_job = exec_result.scalar_one_or_none()
        if not result_job:
            return None

        if result_job:
            DataIngestionJob.model_validate(result_job)

            result_job.status_message = status_message
            if state is not None:
                result_job.state = state
            if result is not None:
                result_job.result = result
            if state == IngestionState.FINISHED and result_job.finished_at is None:
                # Auto-stamp on the FIRST transition to FINISHED.  IS NULL
                # guard makes it idempotent — re-running update on an
                # already-FINISHED row leaves the original timestamp intact.
                # Server-side ``func.now()`` matches claim_job's locked_at.
                result_job.finished_at = func.now()

            merged_meta = {
                **self.sanitize_for_json(result_job.meta or {}),
                **self.sanitize_for_json(metadata or {}),
                "completed_at": (
                    completed_at.isoformat()
                    if completed_at
                    else (
                        datetime.now(UTC).isoformat()
                        if state in (IngestionState.FINISHED,)
                        else None
                    )
                ),
            }
            # #1236 #2A — generic status_history timeline: append every
            # status_message update (with timestamp) to a bounded list
            # so the ops console can show "what happened, when" for
            # every job_type — not just the latest status_message that
            # this same UPDATE overwrites above. Bounded to keep meta
            # payloads tractable on long-lived / retried jobs.
            history = list(merged_meta.get("status_history") or [])
            if status_message:
                history.append(
                    {
                        "message": status_message,
                        "ts": datetime.now(UTC).isoformat(),
                    }
                )
                # Cap to last N to bound the meta payload. 50 covers
                # the busiest job (multi-phase unit_sync, retries) with
                # margin; trim from the head when exceeded.
                if len(history) > 50:
                    history = history[-50:]
                merged_meta["status_history"] = history
            result_job.meta = merged_meta
            await self.session.flush()
            await self.session.refresh(result_job)
        return result_job

    async def release_job(self, job_id: int, pod_id: str) -> bool:
        """Hand a RUNNING job we own back to the queue (#2696).

        The pod is shutting down mid-handler. Same CAS guard as
        ``finish_job`` (``locked_by == pod_id AND state == RUNNING``) and
        the same target as the stale sweep's recoverable bucket:
        NOT_STARTED, unlocked, ``attempts`` preserved so ``claim_job``'s
        retry cap still counts this run. Any poller re-dispatches it on
        its next tick instead of after ``STALE_JOB_TIMEOUT_MINUTES``.

        Returns True when the row was ours and is back in the queue.
        """
        result = await self.session.execute(
            update(DataIngestionJob)
            .where(
                col(DataIngestionJob.id) == job_id,
                col(DataIngestionJob.locked_by) == pod_id,
                col(DataIngestionJob.state) == IngestionState.RUNNING,
            )
            .values(
                state=IngestionState.NOT_STARTED,
                locked_by=None,
                locked_at=None,
                is_current=False,
                run_after=None,
            )
            .returning(col(DataIngestionJob.id))
        )
        released = result.scalar_one_or_none() is not None
        await self.session.commit()
        return released

    async def finish_job(
        self,
        job_id: int,
        pod_id: str,
        result: IngestionResult,
        status_message: str | None = None,
        metadata: dict | None = None,
    ) -> bool:
        """Atomic compare-and-set transition to ``FINISHED`` for the owning pod.

        Plan 310 review finding **B-C1** — the prior ``update_ingestion_job``
        FINISHED path did a ``SELECT … WHERE id`` then mutated state without
        a CAS guard, so a pod whose heartbeat failed during a DB outage could
        complete its handler AFTER another pod recovered the row and
        re-claimed it; its FINISHED write then clobbered the new owner's
        RUNNING state.

        This method enforces the missing CAS:

            UPDATE data_ingestion_jobs
            SET state=FINISHED, result=:result, finished_at=…, meta=…, …
            WHERE id=:job_id AND locked_by=:pod_id AND state=RUNNING
            RETURNING id

        Returns:
            True  — the row was ours and we wrote FINISHED (rowcount==1).
            False — we were preempted between handler completion and this
                    write (rowcount==0).  The caller must NOT retry, must
                    NOT re-raise, and must let the new owner close the row.

        Atomicity:
            ``locked_by == pod_id AND state == RUNNING`` makes meta-merge
            safe: only the lock owner can write meta while it holds the
            lock, so SELECT-then-merge-then-UPDATE-with-CAS has no TOCTOU
            window for the same row.

        Idempotent ``finished_at`` (Plan 310-C observability): use
            ``coalesce(finished_at, now())`` — matches the ``started_at``
            pattern in ``claim_job`` (the CAS UPDATE has no Python read step
            we could guard with an ``IS NULL`` check, so the coalesce keeps
            an already-stamped timestamp intact).

        Optional kwargs (``status_message``, ``metadata``) match the
        ``update_ingestion_job`` shape so the runner can swap call sites
        without losing fields.  When omitted, those columns are not
        touched (we don't NULL them out).
        """
        # Pre-read meta so we can merge with any new metadata.  Safe under
        # the WHERE-CAS: if we're preempted between this read and the
        # UPDATE, the UPDATE matches no row, the merged dict is dropped,
        # and the new owner's eventual finish_job writes its own meta.
        values: dict = {
            "state": IngestionState.FINISHED,
            "result": result,
            "finished_at": func.coalesce(col(DataIngestionJob.finished_at), func.now()),
        }
        if status_message is not None:
            values["status_message"] = status_message

        if metadata is not None:
            existing = await self.session.execute(
                select(DataIngestionJob.meta).where(
                    col(DataIngestionJob.id) == job_id,
                    col(DataIngestionJob.locked_by) == pod_id,
                    col(DataIngestionJob.state) == IngestionState.RUNNING,
                )
            )
            existing_meta = existing.scalar_one_or_none() or {}
            merged_meta = {
                **self.sanitize_for_json(existing_meta),
                **self.sanitize_for_json(metadata),
                "completed_at": datetime.now(UTC).isoformat(),
            }
            values["meta"] = merged_meta

        result_obj = await self.session.execute(
            update(DataIngestionJob)
            .where(
                col(DataIngestionJob.id) == job_id,
                col(DataIngestionJob.locked_by) == pod_id,
                col(DataIngestionJob.state) == IngestionState.RUNNING,
            )
            .values(**values)
            .returning(col(DataIngestionJob.id))
        )
        updated_id = result_obj.scalar_one_or_none()
        await self.session.commit()
        return updated_id is not None

    async def heartbeat(self, job_id: int, pod_id: str) -> int:
        """Refresh ``locked_at`` on a RUNNING job we still own.

        The Plan 310-C runner spawns a heartbeat task per active job that
        wakes every ``STALE_JOB_TIMEOUT_MINUTES / 4`` and calls this
        method.  Without it, the safety poller's stale-lock sweep would
        falsely classify any legitimately long-running job as a crashed
        pod once its runtime exceeds the timeout window — leading to the
        same row being claimed by a second pod.

        The WHERE clause guards against three failure modes:

        - ``locked_by == pod_id`` — refuse to refresh someone else's
          lock if a sweep already preempted us; the next preemption
          check in the runner will then exit cleanly.
        - ``state == RUNNING`` — refuse to revive a row that the runner
          (or an admin) already moved out of RUNNING (cancelled,
          finished, recovered).

        Returns the rowcount actually updated (0 or 1) so the caller
        can detect preemption and stop the heartbeat loop.
        """
        result = await self.session.execute(
            update(DataIngestionJob)
            .where(
                col(DataIngestionJob.id) == job_id,
                col(DataIngestionJob.locked_by) == pod_id,
                col(DataIngestionJob.state) == IngestionState.RUNNING,
            )
            .values(locked_at=func.now())
        )
        await self.session.commit()
        # ``rowcount`` is a SQLAlchemy ``Result`` attribute populated by
        # the UPDATE driver — Pyright's stubs don't expose it, so guard
        # via ``hasattr`` (matches the pattern in ``mark_job_as_current``).
        if result is not None and hasattr(result, "rowcount"):
            return int(cast(int, result.rowcount) or 0)
        return 0

    async def set_started_at(self, job_id: int) -> None:
        """Stamp ``started_at`` on the FIRST successful claim only.

        Idempotent via the ``started_at IS NULL`` guard — retries (every
        subsequent claim_job after the original pod crashed and the safety
        sweep recovered the row) call this again but the UPDATE matches no
        row, leaving the original timestamp intact.  This is the property
        that lets ``finished_at - started_at`` measure total wall-clock
        duration across retries; ``locked_at`` (refreshed on every claim)
        answers a different question.

        Does not commit — leaves transaction control to the caller (the
        ``run_job`` runner in Plan 310C), matching ``update_ingestion_job``.
        """
        await self.session.execute(
            update(DataIngestionJob)
            .where(
                col(DataIngestionJob.id) == job_id,
                col(DataIngestionJob.started_at).is_(None),
            )
            .values(started_at=func.now())
        )

    async def get_job_by_id(self, job_id: int) -> DataIngestionJob | None:
        stmt = select(DataIngestionJob).where(DataIngestionJob.id == job_id)
        exec_result = await self.session.execute(stmt)
        job = exec_result.scalar_one_or_none()
        if job:
            await self.session.refresh(job)
        return job

    async def get_jobs_by_year(self, year: int) -> list[DataIngestionJob]:
        stmt = select(DataIngestionJob).where(DataIngestionJob.year == year)
        stmt = stmt.order_by(col(DataIngestionJob.id).desc())
        exec_result = await self.session.execute(stmt)
        return list(exec_result.scalars().all())

    async def list_jobs_by_pipeline_id(
        self, pipeline_id: UUID
    ) -> list[DataIngestionJob]:
        """Return every job that shares the given ``pipeline_id``.

        Plan 310C — backs the ``GET /sync/pipelines/{pipeline_id}`` endpoint
        so dashboards can render the whole multi-step run (parent + fan-out
        children seeded by ``_enqueue_stale_recalculations``) in id order.

        ``populate_existing=True`` is required for Plan 310D's SSE polling
        endpoint (``GET /sync/pipelines/{pipeline_id}/stream``): the runner
        writes job state changes (claim, FINISHED, status_message) on its
        OWN ``SessionLocal()`` connection, so without this flag SQLAlchemy's
        identity map would serve the SSE session a stale cached row on
        every poll and the change-detection (``snapshot != last_snapshot``)
        would never fire.  The one-shot read endpoint pays no cost for the
        flag (its session lives one request), so we set it here rather than
        plumbing a ``populate_existing`` kwarg through.
        """
        stmt = (
            select(DataIngestionJob)
            .where(DataIngestionJob.pipeline_id == pipeline_id)
            .order_by(col(DataIngestionJob.id).asc())
            .execution_options(populate_existing=True)
        )
        exec_result = await self.session.execute(stmt)
        return list(exec_result.scalars().all())

    async def list_pipelines_paginated(
        self,
        *,
        pipeline_status: PipelineStatus | None = None,
        job_type: str | None = None,
        module_type_id: int | None = None,
        year: int | None = None,
        has_errors: bool | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[PipelineGroup], int]:
        """Paginated, filtered list of pipelines for the ops console (#1234).

        The pagination unit is the *pipeline* (one ``pipeline_id`` = a
        parent + its fan-out children), never the job row — children
        must not split across pages.  A pipeline qualifies when it has
        at least one row matching the row-level filters; ``has_errors``
        is evaluated at the pipeline level.

        **Phase 3 read-flip (#1236):** ``pipeline_status`` filters on
        ``pipelines.status`` (the authoritative, durable status the
        runner recompute-and-stores).  This replaced the previous
        ``state``/``result`` job-level filters; the URL contract and
        the response's ``progress.done`` now share one source of
        truth.  ``has_errors`` likewise pivots: True ⇔ ``status IN
        (PARTIAL, FAILED)``; False ⇔ ``status NOT IN (...)``.

        Rows with ``pipeline_id IS NULL`` (a parent that failed before
        fan-out, so it never minted a pipeline) surface as synthetic
        *pipelines-of-one* so operators still see them.  Orphans have
        no ``Pipeline`` row to filter on, so a ``pipeline_status``
        filter excludes them entirely; ``has_errors`` for orphans
        falls back to job-derived (FINISHED+ERROR).

        Grouping is done in SQL with ``GROUP BY`` + ``MAX(id)`` (no
        ``DISTINCT ON`` — not portable to the SQLite unit-test fixture),
        then the per-page rows are fetched in one ``IN`` query and
        grouped in Python.

        Returns ``(groups, total)`` where ``groups`` is the requested
        page ordered newest-first by latest job id and ``total`` is the
        full match count for pagination.
        """
        # Row-level filters (still applied per-job — these describe the
        # pipeline's scope/provenance, which lives on the parent row).
        conds = []
        if job_type is not None:
            conds.append(col(DataIngestionJob.job_type) == job_type)
        if module_type_id is not None:
            conds.append(col(DataIngestionJob.module_type_id) == module_type_id)
        if year is not None:
            conds.append(col(DataIngestionJob.year) == year)
        if since is not None:
            conds.append(col(DataIngestionJob.started_at) >= since)
        if until is not None:
            conds.append(col(DataIngestionJob.started_at) <= until)
        if q:
            conds.append(
                col(DataIngestionJob.status_message).ilike(
                    f"%{escape_like(q)}%", escape="\\"
                )
            )

        # Pipeline-level status filter (Phase 3 read-flip): collect the
        # set of pipeline_ids whose ``pipelines.status`` matches the
        # caller's filter.  Cheap (indexed on status) and short-circuits
        # the rest of the query when no pipeline qualifies.
        status_pids: set[UUID] | None = None
        error_pids: set[UUID] | None = None
        if pipeline_status is not None:
            pst_stmt = select(Pipeline.id).where(
                col(Pipeline.status) == pipeline_status.value
            )
            status_pids = {r[0] for r in (await self.session.execute(pst_stmt)).all()}
        if has_errors is not None:
            err_stmt = select(Pipeline.id).where(
                col(Pipeline.status).in_(
                    [PipelineStatus.PARTIAL.value, PipelineStatus.FAILED.value]
                )
            )
            error_pids = {r[0] for r in (await self.session.execute(err_stmt)).all()}

        # Grouped pipelines: (pipeline_id, latest job id).
        grouped_stmt = (
            select(
                DataIngestionJob.pipeline_id,
                func.max(col(DataIngestionJob.id)).label("latest_id"),
            )
            .where(col(DataIngestionJob.pipeline_id).isnot(None), *conds)
            .group_by(col(DataIngestionJob.pipeline_id))
        )
        grouped = (await self.session.execute(grouped_stmt)).all()

        # Orphans: each NULL-pipeline row is its own pipeline-of-one.
        # A pipeline_status filter excludes them by construction (no
        # ``Pipeline`` row to match).  ``has_errors`` for orphans falls
        # back to the job-derived oracle since they never minted a row.
        if pipeline_status is not None:
            orphan_ids: list[int] = []
        else:
            orphan_conds = list(conds)
            if has_errors is True:
                orphan_conds += [
                    col(DataIngestionJob.state) == IngestionState.FINISHED,
                    col(DataIngestionJob.result) == IngestionResult.ERROR,
                ]
            elif has_errors is False:
                orphan_conds.append(
                    or_(
                        col(DataIngestionJob.state) != IngestionState.FINISHED,
                        col(DataIngestionJob.result) != IngestionResult.ERROR,
                        col(DataIngestionJob.result).is_(None),
                    )
                )
            orphan_stmt = select(col(DataIngestionJob.id)).where(
                col(DataIngestionJob.pipeline_id).is_(None), *orphan_conds
            )
            orphan_ids = [r[0] for r in (await self.session.execute(orphan_stmt)).all()]

        # Merge + order newest-first by latest id, then paginate.
        merged: list[tuple[int, UUID | None, int]] = []
        for pid, latest_id in grouped:
            if status_pids is not None and pid not in status_pids:
                continue
            if error_pids is not None:
                in_errors = pid in error_pids
                if has_errors is True and not in_errors:
                    continue
                if has_errors is False and in_errors:
                    continue
            merged.append((latest_id, pid, latest_id))
        for oid in orphan_ids:
            merged.append((oid, None, oid))
        merged.sort(key=lambda t: t[0], reverse=True)
        total = len(merged)
        page = merged[offset : offset + limit]

        page_pids = [pid for _, pid, _ in page if pid is not None]
        page_orphan_ids = [k for _, pid, k in page if pid is None]

        by_pid: dict[UUID, list[DataIngestionJob]] = {}
        if page_pids:
            jstmt = (
                select(DataIngestionJob)
                .where(col(DataIngestionJob.pipeline_id).in_(page_pids))
                .order_by(col(DataIngestionJob.id).asc())
            )
            for job in (await self.session.execute(jstmt)).scalars().all():
                by_pid.setdefault(job.pipeline_id, []).append(job)

        # Phase 3 read-flip: bulk-fetch the matching ``Pipeline`` rows so
        # the endpoint can pass ``pipeline.status`` into
        # ``compute_pipeline_progress`` without N+1 queries.
        by_pl: dict[UUID, Pipeline] = {}
        if page_pids:
            pstmt = select(Pipeline).where(col(Pipeline.id).in_(page_pids))
            for pl in (await self.session.execute(pstmt)).scalars().all():
                by_pl[pl.id] = pl

        by_orphan: dict[int, DataIngestionJob] = {}
        if page_orphan_ids:
            ostmt = select(DataIngestionJob).where(
                col(DataIngestionJob.id).in_(page_orphan_ids)
            )
            for job in (await self.session.execute(ostmt)).scalars().all():
                by_orphan[job.id] = job

        groups: list[PipelineGroup] = []
        for _, pid, key in page:
            if pid is not None:
                groups.append(
                    PipelineGroup(
                        pipeline_id=pid,
                        is_orphan=False,
                        jobs=by_pid.get(pid, []),
                        pipeline=by_pl.get(pid),
                    )
                )
            else:
                job = by_orphan.get(key)
                groups.append(
                    PipelineGroup(
                        pipeline_id=None,
                        is_orphan=True,
                        jobs=[job] if job is not None else [],
                        pipeline=None,
                    )
                )
        return groups, total

    async def get_pipeline_by_id(self, pipeline_id: UUID) -> Pipeline | None:
        """Phase 3 read-flip (#1236): fetch the ``pipelines`` row by id.

        ``compute_pipeline_progress`` uses this for authoritative
        done/has_error.  Returns ``None`` when no row exists (orphan or
        legacy pre-Phase-1 pipeline); callers fall back to job-derived.

        ``populate_existing=True`` so the SSE stream sees the runner's
        post-``finish_job`` status writes — same reasoning as
        ``list_jobs_by_pipeline_id`` above.
        """
        stmt = (
            select(Pipeline)
            .where(col(Pipeline.id) == pipeline_id)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def ensure_pipeline_exists(
        self,
        pipeline_id: UUID,
        *,
        kind: str | None = None,
        entity_type: int | None = None,
        ingestion_method: int | None = None,
        module_type_id: int | None = None,
        year: int | None = None,
    ) -> None:
        """Idempotently create the `pipelines` row (#1236 Phase 1).

        Called from the parent-creation mint sites (not the runner —
        the runner is a terminal actor). Fast-path SELECT skips the
        common already-exists case; the SAVEPOINT around the INSERT
        contains a concurrent-creator ``IntegrityError`` so it never
        poisons the caller's transaction (the #1225 discipline; mirrors
        ``claim_job``'s ``begin_nested`` use here).
        """
        existing = await self.session.execute(
            select(Pipeline.id).where(col(Pipeline.id) == pipeline_id)
        )
        if existing.first() is not None:
            return
        try:
            async with self.session.begin_nested():
                self.session.add(
                    Pipeline(
                        id=pipeline_id,
                        kind=kind,
                        entity_type=entity_type,
                        ingestion_method=ingestion_method,
                        module_type_id=module_type_id,
                        year=year,
                        status=PipelineStatus.NOT_STARTED.value,
                    )
                )
                await self.session.flush()
        except IntegrityError:
            # A concurrent creator won the race — idempotent no-op.
            pass

    async def recompute_pipeline_status(self, pipeline_id: UUID) -> str | None:
        """Recompute-and-store the pipeline's authoritative status (#1236).

        The single source of truth is the pure
        ``compute_pipeline_progress`` over the pipeline's jobs — never
        an incremental accumulator (drift = the #1219 bug class).

        Option (a) — last-child oracle: only writes when
        ``progress.done`` (the terminal that flips it is, by
        definition, the last expected child); a non-terminal call is a
        cheap read + skip. Self-healing: a skipped/lost write is
        recovered by the next terminal or the reconciliation sweep.

        Does NOT commit — the caller owns the transaction boundary
        (the runner wraps this in its post-``finish_job`` isolated
        try/except; the sweep batches). Returns the written status, or
        ``None`` when skipped (no jobs / not done).
        """
        # Local import: pure function, models-only deps; avoids a
        # module-level service→repo edge.
        from app.services.pipeline_progress import compute_pipeline_progress

        jobs = await self.list_jobs_by_pipeline_id(pipeline_id)
        if not jobs:
            return None

        # Phase 5A (#1236) — populate ``pipelines.expected_recalc`` from
        # the live job count.  Replaces ``meta.recalc_jobs_chained`` on
        # the parent job (which Phase 5B then stops reading).  Cheap
        # idempotent UPDATE; runs on every recompute so the column tracks
        # the actual fan-out as recalcs are dispatched, not just at the
        # parent's terminal event.  Dedup-skipped recalcs aren't in
        # ``jobs`` (they live under another ``pipeline_id``) so the
        # count matches the old ``chained`` accumulator by construction
        # — no Fix-2b equivalent needed.
        expected_recalc = sum(1 for j in jobs if j.job_type == "emission_recalc")
        await self.session.execute(
            update(Pipeline)
            .where(col(Pipeline.id) == pipeline_id)
            .values(expected_recalc=expected_recalc, updated_at=func.now())
        )

        progress = compute_pipeline_progress(jobs)
        if not progress["done"]:
            return None  # not the last child — skip (option a)

        errored = [
            j
            for j in jobs
            if j.state == IngestionState.FINISHED and j.result == IngestionResult.ERROR
        ]
        # PARTIAL tier (#1236) — the PM/PO contract for ingest results:
        #   * No errors anywhere → SUCCESS (green badge).
        #   * Root (parent ingest) itself FINISHED+ERROR → FAILED (red);
        #     the data did not land, the chain is broken.
        #   * Root succeeded (SUCCESS or WARNING) and at least one
        #     descendant FINISHED+ERROR → PARTIAL (amber); data DID
        #     land, but a downstream step (emission_recalc /
        #     aggregation / module_emission_recalc) had errors.
        # The root is the lowest-id job in the pipeline (chain_job
        # creates children after the parent, by construction — same
        # rule ``compute_pipeline_progress._find_root`` uses).
        if not errored:
            new_status = PipelineStatus.SUCCESS.value
        else:
            root = min(jobs, key=lambda j: j.id or 0)
            root_failed = (
                root.state == IngestionState.FINISHED
                and root.result == IngestionResult.ERROR
            )
            new_status = (
                PipelineStatus.FAILED.value
                if root_failed
                else PipelineStatus.PARTIAL.value
            )
        # ``last_error`` must carry signal, not the #1219 lie: a
        # ``csv_ingest`` that succeeded then poisoned downstream has
        # ``result=ERROR`` but ``status_message="Success"`` (jobs
        # 2/47/49/74 shape). Prefer an errored job whose message is
        # NOT "Success"; fall back to the first errored only if every
        # one is uninformative. (Phase 2 backfill reuses this logic
        # across all history — must not write "last_error: Success".)
        last_error: str | None = None
        if errored:
            informative = [
                j
                for j in errored
                if (j.status_message or "").strip().lower() != "success"
            ]
            last_error = (informative or errored)[0].status_message
        started = [j.started_at for j in jobs if j.started_at is not None]
        finished = [j.finished_at for j in jobs if j.finished_at is not None]
        await self.session.execute(
            update(Pipeline)
            .where(col(Pipeline.id) == pipeline_id)
            .values(
                status=new_status,
                job_count=len(jobs),
                error_count=len(errored),
                started_at=min(started) if started else None,
                finished_at=max(finished) if finished else None,
                last_error=last_error,
                updated_at=func.now(),
            )
        )
        return new_status

    async def find_orphan_aggregation_pipelines(self) -> list[UUID]:
        """Identify pipelines whose trailing aggregation never fired.

        Durable backstop for the
        ``emission_recalc_handler._is_last_recalc_sibling`` coalescing
        gate's known failure modes (see the gate's own docstring for
        the full enumeration; load-bearing summary: an errored or
        pod-killed sibling never advances the counter, so the
        survivor that *would* have been "last" sees N-1/N and
        declines to fan out).

        A pipeline is an orphan when ALL of:

        - ``Pipeline.status == RUNNING`` (not already terminal — once
          status is SUCCESS / PARTIAL / FAILED the chain is closed
          and an aggregation rerun would be redundant or unwanted).
        - ``Pipeline.expected_recalc`` is set (Phase 5A wrote it; if
          NULL the pipeline never had recalc fan-out planned and
          there's nothing to recover).
        - Every ``emission_recalc`` sibling is ``FINISHED`` (any
          result) AND the count >= ``expected_recalc``.
        - Zero ``aggregation`` job rows for the pipeline.

        Returns the pipeline_ids only — the caller fires the
        aggregation via ``chain_job`` so the dispatch + post-commit
        run_job lifecycle stays in one place (importing ``chain_job``
        from the repo would re-introduce the cycle ``_chain`` was
        extracted to break).
        """
        # Step 1: every pipeline_id that has any emission_recalc job.
        recalc_pids = (
            await self.session.execute(
                select(col(DataIngestionJob.pipeline_id))
                .where(
                    col(DataIngestionJob.pipeline_id).isnot(None),
                    col(DataIngestionJob.job_type) == "emission_recalc",
                )
                .distinct()
            )
        ).all()
        candidate_pids = [r[0] for r in recalc_pids if r[0] is not None]

        orphans: list[UUID] = []
        for pid in candidate_pids:
            pipeline = (
                await self.session.execute(
                    select(Pipeline).where(col(Pipeline.id) == pid)
                )
            ).scalar_one_or_none()
            if pipeline is None:
                continue
            if pipeline.status != PipelineStatus.RUNNING:
                continue
            if pipeline.expected_recalc is None:
                continue
            siblings = (
                (
                    await self.session.execute(
                        select(DataIngestionJob).where(
                            col(DataIngestionJob.pipeline_id) == pid,
                            col(DataIngestionJob.job_type) == "emission_recalc",
                        )
                    )
                )
                .scalars()
                .all()
            )
            if len(siblings) < int(pipeline.expected_recalc):
                continue
            if any(s.state != IngestionState.FINISHED for s in siblings):
                continue
            agg_count = (
                await self.session.execute(
                    select(func.count(col(DataIngestionJob.id))).where(
                        col(DataIngestionJob.pipeline_id) == pid,
                        col(DataIngestionJob.job_type) == "aggregation",
                    )
                )
            ).scalar_one()
            if agg_count and int(agg_count) > 0:
                continue
            orphans.append(pid)
        return orphans

    async def reconcile_pipeline_statuses(self) -> dict:
        """Phase-1 standalone reconciliation sweep (#1236).

        The durable backstop for the runner's isolated post-finish
        write: that write log-and-skips on any DB error, so status can
        lag. This recomputes-and-stores every NON-TERMINAL pipeline that
        has jobs (idempotent; commits per pipeline so a mid-sweep failure
        keeps prior fixes). Terminal pipelines are skipped: a re-run is a
        new pipeline, so their status and job set never change again, and
        sweeping them made the sweep O(all pipelines ever) -- 240 rows x 5
        statements every minute on every worker pod, 5 s of CPU per sweep
        on dev (2026-09-23, #2696).

        Returns ``{"checked": n, "corrected": m}``.
        """
        pid_rows = await self.session.execute(
            select(col(DataIngestionJob.pipeline_id))
            .join(Pipeline, col(Pipeline.id) == col(DataIngestionJob.pipeline_id))
            .where(col(Pipeline.status).notin_(TERMINAL_PIPELINE_STATUSES))
            .distinct()
        )
        pids = [r[0] for r in pid_rows.all()]
        checked = 0
        corrected = 0
        for pid in pids:
            checked += 1
            before = (
                await self.session.execute(
                    select(col(Pipeline.status)).where(col(Pipeline.id) == pid)
                )
            ).scalar_one_or_none()
            after = await self.recompute_pipeline_status(pid)
            await self.session.commit()
            if after is not None and after != before:
                corrected += 1
        return {"checked": checked, "corrected": corrected}

    async def get_current_pipeline_id_for_module(
        self,
        module_type_id: int,
        year: int | None = None,
    ) -> UUID | None:
        """Return the most recent active pipeline whose any-job touches
        the given ``module_type_id`` (and optionally ``year``).

        Plan 310-D — backs the ``CarbonReportModuleRead.current_pipeline_id``
        field so the frontend can show a "Recalculating..." badge while
        a bulk pipeline is in flight.  "Active" means a non-terminal
        state: ``NOT_STARTED``, ``QUEUED``, or ``RUNNING``.  ``FINISHED``
        and any ``CANCELLED``/error states are excluded — once the
        terminal write lands, the badge clears.

        We scope by ``module_type_id`` (and year, for the read endpoint
        that's already keyed by year) and pick the **most recent** one
        by job id when multiple active pipelines exist (rare but possible
        — e.g. if a follow-up factor sync chains while an earlier ingest
        chain is still aggregating).  The frontend subscribes to a
        single pipeline, so returning more than one would force the
        caller to pick anyway.

        ``pipeline_id`` is allowed to be NULL on legacy rows; the
        ``isnot(None)`` guard ensures we only consider chained jobs.

        Returns ``None`` when no active pipeline matches.

        Resolved during the dev-rebase of PR #1053 (PR5) on top of #1052:
        PR5 needs the optional ``year`` filter for the carbon-report
        service caller, which is keyed by year.  Strict superset of #1052's
        signature — when ``year=None`` the filter is omitted, matching
        the original behavior.
        """
        stmt = (
            select(DataIngestionJob.pipeline_id)
            .where(
                col(DataIngestionJob.module_type_id) == module_type_id,
                col(DataIngestionJob.pipeline_id).isnot(None),
                col(DataIngestionJob.state).in_(
                    [
                        IngestionState.NOT_STARTED,
                        IngestionState.QUEUED,
                        IngestionState.RUNNING,
                    ]
                ),
            )
            .order_by(col(DataIngestionJob.id).desc())
            .limit(1)
        )
        if year is not None:
            stmt = stmt.where(col(DataIngestionJob.year) == year)

        exec_result = await self.session.execute(stmt)
        row = exec_result.first()
        if row is None:
            return None
        return row[0]

    async def get_current_pipeline_ids_for_modules(
        self,
        module_type_ids: list[int],
        year: int,
    ) -> dict[int, UUID]:
        """Bulk-fetch sibling of ``get_current_pipeline_id_for_module``.

        Plan 310-D — backs ``CarbonReportModuleService.list_modules``
        which previously did one query per module (an N+1 on a
        frontend-facing endpoint).  A typical carbon report has ~10
        modules → this collapses 10 round-trips into one.

        Returns ``{module_type_id: pipeline_id}`` for every module
        in ``module_type_ids`` that has at least one active
        (NOT_STARTED/QUEUED/RUNNING) pipeline-attached job for the
        given ``year``.  Modules without an active pipeline are
        absent from the dict — callers use ``.get(...)`` and treat
        missing keys as "no badge".

        Implementation: single ``WHERE module_type_id IN (...) AND
        year = :year AND ...`` query returns every active pipeline
        row for the requested modules; per-module "most recent"
        picking happens in Python.  ``DISTINCT ON (module_type_id)``
        would let PG do it server-side but isn't portable to the
        SQLite-backed unit-test fixture, and at the realistic input
        size (≤20 modules × ≤few active rows each) the in-memory
        pick is free.

        Empty input → empty dict (no query fired).
        """
        if not module_type_ids:
            return {}

        stmt = (
            select(
                DataIngestionJob.module_type_id,
                DataIngestionJob.pipeline_id,
                DataIngestionJob.id,
            )
            .where(
                col(DataIngestionJob.module_type_id).in_(module_type_ids),
                col(DataIngestionJob.year) == year,
                col(DataIngestionJob.pipeline_id).isnot(None),
                col(DataIngestionJob.state).in_(
                    [
                        IngestionState.NOT_STARTED,
                        IngestionState.QUEUED,
                        IngestionState.RUNNING,
                    ]
                ),
            )
            .order_by(col(DataIngestionJob.id).desc())
        )
        exec_result = await self.session.execute(stmt)

        # The ORDER BY id DESC means the first row we see for a given
        # module_type_id is the most recent — keep it, ignore later
        # (older) entries.  ``setdefault`` on a dict gives us that
        # "first wins" semantics in one pass.
        picked: dict[int, UUID] = {}
        for row in exec_result.all():
            module_id, pipeline_id, _job_id = row
            if module_id is None or pipeline_id is None:
                continue
            picked.setdefault(module_id, pipeline_id)
        return picked

    async def get_active_year_level_pipeline_ids(self, year: int) -> list[UUID]:
        """Return active ``GLOBAL_PER_YEAR`` pipeline_ids for the given year.

        Plan 310-D / Issue #867 — sibling of ``get_current_pipeline_ids_for_modules``
        for **year-level** pipelines (e.g. the unit-sync chain minted by
        the back-office "create year" flow).  These are not module-scoped
        so the existing module-keyed helper can't see them; the SSE
        watcher on ``DataManagementPage.vue`` reload-rehydrate path needs
        to enumerate them on its own.

        "Active" mirrors the module-scoped sibling: any non-terminal
        state (``NOT_STARTED`` / ``QUEUED`` / ``RUNNING``).  The
        ``pipeline_id IS NOT NULL`` guard is what keeps the result
        empty when the pipeline-stamping side of the unit-sync flow
        hasn't shipped yet — legacy unit_sync jobs stay invisible
        (no SSE stream to attach to anyway), and the watcher idles.

        We dedupe in Python rather than ``DISTINCT`` server-side so
        the SQLite-backed unit-test fixture works the same as PG (the
        pattern used by the module sibling) and the result is ordered
        most-recent-first by job id for deterministic test output.
        """
        stmt = (
            select(DataIngestionJob.pipeline_id, DataIngestionJob.id)
            .where(
                col(DataIngestionJob.entity_type) == EntityType.GLOBAL_PER_YEAR,
                col(DataIngestionJob.year) == year,
                col(DataIngestionJob.pipeline_id).isnot(None),
                col(DataIngestionJob.state).in_(
                    [
                        IngestionState.NOT_STARTED,
                        IngestionState.QUEUED,
                        IngestionState.RUNNING,
                    ]
                ),
            )
            .order_by(col(DataIngestionJob.id).desc())
        )
        exec_result = await self.session.execute(stmt)

        # Multiple jobs can share one pipeline_id (parent + fan-out
        # children — same pattern as module pipelines).  Dedupe while
        # preserving the id-DESC traversal order so the first
        # occurrence (most recent job) wins.
        seen: set[UUID] = set()
        ordered: list[UUID] = []
        for row in exec_result.all():
            pipeline_id, _job_id = row
            if pipeline_id is None:
                continue
            if pipeline_id in seen:
                continue
            seen.add(pipeline_id)
            ordered.append(pipeline_id)
        return ordered

    # ---- Plan 310A: atomic claim, recovery, poller helpers ----

    def _build_combo_where(self, job: DataIngestionJob):
        """Build WHERE clause for the same module/det/target/method/year combo."""
        where = and_(
            col(DataIngestionJob.target_type) == job.target_type,
            col(DataIngestionJob.ingestion_method) == job.ingestion_method,
            col(DataIngestionJob.year) == job.year,
        )
        if job.module_type_id is None:
            where = and_(where, col(DataIngestionJob.module_type_id).is_(None))
        else:
            where = and_(
                where, col(DataIngestionJob.module_type_id) == job.module_type_id
            )
        if job.data_entry_type_id is None:
            where = and_(where, col(DataIngestionJob.data_entry_type_id).is_(None))
        else:
            where = and_(
                where,
                col(DataIngestionJob.data_entry_type_id) == job.data_entry_type_id,
            )
        return where

    async def claim_job(self, job_id: int, pod_id: str) -> bool:
        """Atomically claim a job for execution.

        Two-step transaction:
        1. Unset is_current on previous current row (if any) for the same combo.
        2. Atomic UPDATE that flips to RUNNING + is_current + locked_by.
           The partial unique index trips here if a concurrent claimer already set
           is_current=TRUE on a different row for the same combo.

        Returns True if claimed, False otherwise.
        """
        job = await self.get_job_by_id(job_id)
        if job is None:
            return False

        # Wrap both steps in a SAVEPOINT so a failed Step 2 rolls back
        # Step 1's demote without touching the outer transaction.  Without
        # this, an unsuccessful claim (locked, attempts exhausted, run_after
        # in future, …) would silently strip the previous is_current sibling
        # of its current marker.
        # MODULE_UNIT_SPECIFIC jobs are excluded from the is_current slot
        # entirely (see ``mark_job_as_current``): they must neither demote
        # the module-level per-year sibling (Step 1) nor claim the slot
        # (Step 2), since the per-year backoffice config reads only
        # per-year jobs and a unit upload would otherwise blank its card.
        set_current = job.entity_type != EntityType.MODULE_UNIT_SPECIFIC
        try:
            async with self.session.begin_nested():
                # Step 1 — clear previous is_current for the same combo,
                # but only for siblings that are NOT currently RUNNING.
                # Demoting a RUNNING sibling would let two pods process
                # the same combo concurrently — the partial unique index
                # can't catch it once the demote commits.
                if set_current:
                    combo_where = and_(
                        col(DataIngestionJob.is_current),
                        col(DataIngestionJob.id) != job_id,
                        col(DataIngestionJob.state) != IngestionState.RUNNING,
                        self._build_combo_where(job),
                    )
                    await self.session.execute(
                        update(DataIngestionJob)
                        .where(combo_where)
                        .values(is_current=False)
                    )

                # Step 2 — atomic claim
                result = await self.session.execute(
                    update(DataIngestionJob)
                    .where(
                        col(DataIngestionJob.id) == job_id,
                        col(DataIngestionJob.state).in_(
                            [IngestionState.NOT_STARTED, IngestionState.QUEUED]
                        ),
                        col(DataIngestionJob.locked_by).is_(None),
                        col(DataIngestionJob.attempts)
                        < col(DataIngestionJob.max_attempts),
                        or_(
                            col(DataIngestionJob.run_after).is_(None),
                            col(DataIngestionJob.run_after) <= func.now(),
                        ),
                    )
                    .values(
                        locked_by=pod_id,
                        locked_at=func.now(),
                        # Stamp ``started_at`` atomically with the RUNNING
                        # transition so a crash between this commit and the
                        # runner doing work cannot leave the column NULL.
                        # ``coalesce`` preserves the original timestamp on
                        # retry-claim — ``finished_at - started_at`` then
                        # measures total wall-clock duration across retries.
                        started_at=func.coalesce(
                            col(DataIngestionJob.started_at), func.now()
                        ),
                        state=IngestionState.RUNNING,
                        is_current=set_current,
                        attempts=col(DataIngestionJob.attempts) + 1,
                    )
                    .returning(col(DataIngestionJob.id))
                )
                if result.scalar_one_or_none() is None:
                    raise _ClaimUnavailable
        except _ClaimUnavailable:
            # Expected non-claim outcome (locked, attempts exhausted,
            # run_after in the future, …).  Debug-level so the polling
            # loop doesn't flood production logs but operators can still
            # opt in when triaging "why didn't this job get picked up".
            logger.debug(
                "claim_job: job_id=%s not claimable (locked/attempts/run_after)",
                job_id,
            )
            return False
        except IntegrityError:
            # Step 2 tripped the partial unique index
            # ``ix_data_ingestion_jobs_is_current_unique`` — another pod
            # already flipped a sibling for the same combo to
            # is_current=TRUE.  Expected on rare two-pod races; if it
            # repeats for the same job_id the row is permanently stuck
            # and operators need visibility.  WARN with exc_info so
            # log aggregation surfaces the IntegrityError detail.
            logger.warning(
                "claim_job IntegrityError on job_id=%s",
                job_id,
                exc_info=True,
            )
            return False

        await self.session.commit()
        return True

    async def sweep_stuck_running_jobs(
        self, stale_timeout_minutes: int
    ) -> tuple[int, int]:
        """Auto-recovery sweep for jobs stuck in RUNNING after a pod crash.

        The poller calls this once per tick.  Jobs whose ``locked_at`` is
        older than the stale window are split into three buckets:

        - **MODULE_UNIT_SPECIFIC** (#2700 Part 2) — never auto-retried,
          regardless of ``attempts`` remaining.  Always abandoned straight
          to FINISHED+ERROR.  This upload path is append-only with no
          delete-before-insert and almost no DB uniqueness constraint on
          ``data_entries`` (see
          ``docs/src/implementation-plans/2700-module-unit-specific-no-auto-retry.md``),
          so a dead job may already have committed some batches
          (``data_session`` commits per ``INGEST_COPY_BATCH_SIZE`` batch,
          not once at the end) — resetting it to NOT_STARTED for reclaim
          would let a retry re-``COPY`` rows a prior attempt already
          wrote, duplicating them silently.  A human must verify and
          clean up before re-uploading; there is no safe automated retry
          for this entity type.

        - **Recoverable** (every other entity type, ``attempts <
          max_attempts``) — reset to NOT_STARTED so the next poll cycle
          can re-dispatch them.  Unlike ``recover_job`` (the manual API
          path, which resets ``attempts=0`` on operator intent), this
          preserves ``attempts`` so a genuinely broken job that crashes
          every claim can't loop forever — once ``attempts`` reaches
          ``max_attempts`` the next sweep abandons it.  Safe for these
          entity types because their handlers delete-and-reinsert their
          scope on every attempt (``MODULE_PER_YEAR``) or otherwise don't
          write ``data_entries`` at all.

        - **Abandoned, attempts exhausted** — moved to ``state=FINISHED,
          result=ERROR`` with a diagnostic ``status_message``.  Operators
          see the failure on the dashboard instead of a silently-stuck
          row.

        Returns ``(recovered_count, abandoned_count)`` — the latter sums
        both abandon reasons; each row's own ``status_message``
        distinguishes them.

        ``locked_at`` is refreshed by the 310-C runner's per-job
        heartbeat (``_heartbeat_loop``, every quarter of the stale
        window), so a healthy long-running job never trips this sweep —
        the timeout bounds *crash recovery latency* only.  Staleness
        here means the owning pod stopped heartbeating: crashed, was
        evicted, or was SIGTERMed mid-job (stage incident 2026-07-17).
        """
        stale_filter = stale_running_clause(stale_job_cutoff(stale_timeout_minutes))
        is_module_unit_specific = col(DataIngestionJob.entity_type) == (
            EntityType.MODULE_UNIT_SPECIFIC
        )
        is_not_module_unit_specific = col(DataIngestionJob.entity_type) != (
            EntityType.MODULE_UNIT_SPECIFIC
        )

        # Bucket 1: MODULE_UNIT_SPECIFIC — abandon unconditionally, before
        # the other two buckets run, so neither can also match this row
        # (both explicitly exclude this entity type below, but ordering
        # first plus the shared state==RUNNING in stale_filter is a
        # second, structural guarantee: once this UPDATE moves a row out
        # of RUNNING, the later queries' stale_filter no longer sees it).
        no_retry_abandoned = await self.session.execute(
            update(DataIngestionJob)
            .where(stale_filter, is_module_unit_specific)
            .values(
                state=IngestionState.FINISHED,
                result=IngestionResult.ERROR,
                finished_at=func.now(),
                status_message=(
                    "Job stopped mid-run (pod lost or crashed) and cannot be "
                    "safely retried automatically — this upload has no "
                    "duplicate protection. Verify data_entries for this "
                    "report against the source file before re-uploading; "
                    "delete any rows this job may have already written."
                ),
            )
            .returning(col(DataIngestionJob.id))
        )
        no_retry_abandoned_ids = list(no_retry_abandoned.scalars().all())

        # Bucket 2: still has retries left → unlock and let claim_job pick
        # it up next cycle.  Preserve ``attempts`` so claim_job's
        # ``attempts < max_attempts`` guard caps the retry count.
        recovered = await self.session.execute(
            update(DataIngestionJob)
            .where(
                stale_filter,
                col(DataIngestionJob.attempts) < col(DataIngestionJob.max_attempts),
                is_not_module_unit_specific,
            )
            .values(
                state=IngestionState.NOT_STARTED,
                locked_by=None,
                locked_at=None,
                is_current=False,
                run_after=None,
            )
            .returning(col(DataIngestionJob.id))
        )
        recovered_ids = list(recovered.scalars().all())

        # Bucket 3: out of retries → mark FINISHED+ERROR loud and clear.
        abandoned = await self.session.execute(
            update(DataIngestionJob)
            .where(
                stale_filter,
                col(DataIngestionJob.attempts) >= col(DataIngestionJob.max_attempts),
                is_not_module_unit_specific,
            )
            .values(
                state=IngestionState.FINISHED,
                result=IngestionResult.ERROR,
                # Terminal transition — stamp finished_at so the dashboard
                # query sees auto-abandoned rows alongside normal completions.
                finished_at=func.now(),
                status_message=(
                    "Auto-recovery: pod-crash sweep found this job RUNNING past "
                    "the stale-timeout window with attempts >= max_attempts.  "
                    "Marking FINISHED+ERROR.  If the underlying issue is fixed, "
                    "create a new job — this row's attempts counter is exhausted."
                ),
            )
            .returning(col(DataIngestionJob.id))
        )
        abandoned_ids = list(abandoned.scalars().all())

        await self.session.commit()
        return len(recovered_ids), len(abandoned_ids) + len(no_retry_abandoned_ids)

    async def recover_job(
        self, job_id: int, stale_timeout_minutes: int
    ) -> DataIngestionJob | None:
        """Reset a job stuck in RUNNING (pod crash) back to NOT_STARTED.

        Atomic UPDATE — safe under concurrent claim/recover.  Only succeeds
        when locked_at is older than ``stale_timeout_minutes`` (or NULL).
        """
        result = await self.session.execute(
            update(DataIngestionJob)
            .where(
                col(DataIngestionJob.id) == job_id,
                stale_running_clause(stale_job_cutoff(stale_timeout_minutes)),
            )
            .values(
                state=IngestionState.NOT_STARTED,
                locked_by=None,
                locked_at=None,
                is_current=False,
                attempts=0,
                run_after=None,
            )
            .returning(col(DataIngestionJob.id))
        )
        await self.session.commit()
        recovered_id = result.scalar_one_or_none()
        if recovered_id is None:
            return None
        return await self.get_job_by_id(recovered_id)

    def _pending_jobs_query(self, limit: int = 10):
        """Build the query used by the safety poller.

        Uses FOR UPDATE SKIP LOCKED to let multiple pods pick up different jobs.
        """
        return (
            select(DataIngestionJob)
            .where(
                col(DataIngestionJob.state) == IngestionState.NOT_STARTED,
                or_(
                    col(DataIngestionJob.run_after).is_(None),
                    col(DataIngestionJob.run_after) <= func.now(),
                ),
                col(DataIngestionJob.locked_by).is_(None),
                col(DataIngestionJob.attempts) < col(DataIngestionJob.max_attempts),
            )
            .with_for_update(skip_locked=True)
            .limit(limit)
        )

    async def get_latest_jobs_by_year(self, year: int) -> list[DataIngestionJob]:
        """Get the current job for each (module_type_id, target_type) combination.

        Args:
            year: The year to filter jobs by

        Returns:
            List of DataIngestionJob objects where is_current = true
        """
        # // maybe we can optimize, by not giving the meta field ?
        stmt = (
            select(DataIngestionJob)
            .where(
                DataIngestionJob.year == year,
                DataIngestionJob.is_current,
            )
            .order_by(
                col(DataIngestionJob.module_type_id), col(DataIngestionJob.target_type)
            )
        )
        exec_result = await self.session.execute(stmt)
        return list(exec_result.scalars().all())

    async def mark_job_as_current(self, job: DataIngestionJob) -> None:
        """Mark a job as current, unsetting any previous current job.

        This must be called within a transaction to ensure atomicity.
        # TODO: change that. jobs that have started processing can be marked as current,
        # even if they are not finished yet. Goal is to allow the frontend to show the
        # latest job as current, even if it's still processing, instead of showing the
        # previous finished job as current until the new one is finished.
        Only FINISHED AND RUNNING jobs can be marked as current.

        Args:
            job: The DataIngestionJob to mark as current
        """
        if job.state not in (IngestionState.RUNNING, IngestionState.FINISHED):
            logger.warning(
                f"Job {job.id} state {job.state} not eligible for is_current"
            )
            return

        # Issue #1578 — a FINISHED+ERROR job (e.g. a failed CSV
        # re-upload) must not evict the last good job from the
        # "current" slot the backoffice config UI reads
        # (latest_data_job / latest_common_data_job). An ERROR job's
        # meta never carries processed_file_path/rows_processed (only
        # written on the success path), so promoting it blanked the
        # prior upload's filename/rows/download summary even though
        # its DataEntry rows were untouched. WARNING/SUCCESS still
        # promote — their meta is usable and they ARE the latest
        # attempt worth showing.
        if job.state == IngestionState.FINISHED and job.result == IngestionResult.ERROR:
            return

        # MODULE_UNIT_SPECIFIC uploads live on the per-unit module page,
        # not the per-year backoffice config — and nothing reads their
        # is_current flag (year-config skips them; recalc-status + factor
        # staleness look only at per-year / FACTORS / computed jobs).
        # Returning early keeps a unit upload (success OR error) from
        # demoting the module-level per-year data job, which otherwise
        # nulled ``latest_data_job`` and blanked the upload card.
        if job.entity_type == EntityType.MODULE_UNIT_SPECIFIC:
            return

        if job.target_type is None:
            raise ValueError("target_type cannot be None when marking job as current")

        try:
            # Mirror claim_job's invariant: never demote a RUNNING sibling,
            # since that would let two pods process the same combo
            # concurrently (the partial unique index can't catch it once
            # the demote commits).
            where_clause = and_(
                col(DataIngestionJob.is_current),
                col(DataIngestionJob.state) != IngestionState.RUNNING,
                col(DataIngestionJob.module_type_id) == job.module_type_id,
                col(DataIngestionJob.target_type) == job.target_type,
                col(DataIngestionJob.year) == job.year,
                col(DataIngestionJob.ingestion_method) == job.ingestion_method,
            )

            if job.data_entry_type_id is not None:
                where_clause = and_(
                    where_clause,
                    col(DataIngestionJob.data_entry_type_id) == job.data_entry_type_id,
                )
            else:
                # NULL != NULL in SQL — must use IS NULL explicitly
                where_clause = and_(
                    where_clause,
                    col(DataIngestionJob.data_entry_type_id).is_(None),
                )

            logger.debug(f"Unsetting is_current for: {where_clause}")

            # Unset previous current job for this combination
            unset_stmt = (
                update(DataIngestionJob).where(where_clause).values(is_current=False)
            )
            result = await self.session.execute(unset_stmt)
            if result is not None and hasattr(result, "rowcount"):
                logger.info(
                    f"Unset is_current for {result.rowcount} job(s) matching criteria"
                )
            # Set new current job
            job.is_current = True
            await self.session.flush()
            logger.info(f"Job {job.id} marked as current")

        except Exception as e:
            logger.error(f"Failed to mark job {job.id} as current: {e}")
            raise

    async def abort_pipeline(
        self,
        pipeline_id: UUID,
        *,
        user_email: str,
    ) -> list[DataIngestionJob]:
        """Abort every non-terminal job of a pipeline (user-initiated stop).

        Replaces the legacy single-job ``cancel_job`` — that endpoint
        operated on a ``job_id`` and could only ever stop one link of
        a chain, leaving the rest of the pipeline orphaned (csv_ingest
        parent FINISHED but emission_recalc / aggregation children
        still in flight, or vice-versa).  After the pipeline-debug
        refactor (#1236), the durable unit of work IS the pipeline;
        cancellation must follow.

        Marks each job in ``NOT_STARTED / QUEUED / RUNNING`` as
        ``FINISHED + ERROR`` with ``status_message = "Aborted by
        {user_email}"`` and merges ``meta.aborted = True`` for the
        runner's cooperative-cancellation check.

        **Clears ``locked_by``** on those rows: the in-flight handler's
        preemption check at ``runner.py:270`` (``current.locked_by !=
        POD_ID``) trips, the handler rolls back its data session, and
        exits without overwriting our abort.  Without this clear, the
        handler would happily complete its work and flip the row back
        to ``FINISHED + SUCCESS`` seconds after the user clicked abort
        — UX disaster.

        Also recomputes ``pipelines.status`` so the SSE stream's
        next poll surfaces the terminal state.

        Returns the list of jobs actually flipped (excludes already-
        terminal jobs).  Callers use the empty-list case to surface a
        409 ("nothing to abort").
        """
        jobs = await self.list_jobs_by_pipeline_id(pipeline_id)
        non_terminal = [
            j
            for j in jobs
            if j.state
            in (
                IngestionState.NOT_STARTED,
                IngestionState.QUEUED,
                IngestionState.RUNNING,
            )
        ]
        if not non_terminal:
            return []

        now_dt = datetime.now(UTC)
        aborted_at_iso = now_dt.isoformat()
        message = f"Aborted by {user_email}"
        for job in non_terminal:
            job.state = IngestionState.FINISHED
            job.result = IngestionResult.ERROR
            job.status_message = message
            if job.finished_at is None:
                job.finished_at = now_dt
            job.is_current = False
            # Crucial: clears the lock so the in-flight handler's
            # preemption check (see runner.py:270) trips and rolls
            # back the data session.
            job.locked_by = None
            job.meta = {
                **self.sanitize_for_json(job.meta or {}),
                "aborted": True,
                "aborted_by": user_email,
                "aborted_at": aborted_at_iso,
            }

        await self.session.flush()
        # Refresh ``pipelines.status`` so SSE clients see the terminal
        # state on the next poll without waiting for the reconciliation
        # sweep.  Best-effort — log-and-skip on failure mirrors the
        # runner's own post-finish recompute (runner.py:336-348).
        try:
            await self.recompute_pipeline_status(pipeline_id)
        except Exception:
            logger.exception(
                "abort_pipeline: pipeline status recompute failed "
                "(pipeline_id=%s); sweep will heal",
                pipeline_id,
            )
        for job in non_terminal:
            await self.session.refresh(job)
        logger.info(
            "abort_pipeline: pipeline_id=%s aborted %d job(s) by %s",
            pipeline_id,
            len(non_terminal),
            user_email,
        )
        return non_terminal

    async def _get_jobs_by_state(
        self, states: list[IngestionState], negate: bool = False
    ) -> list[DataIngestionJob]:
        """Helper method to fetch jobs filtered by state.

        Args:
            states: List of IngestionState values to filter by
            negate: If True, exclude jobs with these states (use notin_)

        Returns:
            List of DataIngestionJob objects ordered by id descending
        """
        state_filter = (
            col(DataIngestionJob.state).notin_(states)
            if negate
            else col(DataIngestionJob.state).in_(states)
        )
        stmt = (
            select(DataIngestionJob)
            .where(state_filter)
            .order_by(desc(DataIngestionJob.id))
        )
        exec_result = await self.session.execute(stmt)
        return list(exec_result.scalars().all())

    async def get_finished_jobs(self) -> list[DataIngestionJob]:
        """Get all jobs that are in a finished state."""
        return await self._get_jobs_by_state([IngestionState.FINISHED])

    async def get_active_jobs(self) -> list[DataIngestionJob]:
        """Get all jobs that are not in a finished state.
        Used for SSE streaming of job updates.
        """
        return await self._get_jobs_by_state([IngestionState.FINISHED], negate=True)

    async def get_unfinished_prefill_job_id(self, plan_id: int) -> int | None:
        """Newest unfinished ``simulator_plan_prefill`` job of a plan (#2778).

        Lets a reloaded planner find the job its PATCH queued. ``meta`` is
        plain JSON, so the plan is matched in Python like the status route
        does; only the few unfinished prefill jobs are loaded.
        """
        stmt = (
            select(DataIngestionJob)
            .where(
                col(DataIngestionJob.job_type) == "simulator_plan_prefill",
                col(DataIngestionJob.state) != IngestionState.FINISHED,
            )
            .order_by(desc(DataIngestionJob.id))
        )
        for job in (await self.session.execute(stmt)).scalars():
            if ((job.meta or {}).get("config") or {}).get("plan_id") == plan_id:
                return job.id
        return None

    async def get_recalculation_status_by_year(
        self, year: int
    ) -> list[RecalculationStatusRow]:
        """Derive per-(module_type_id, data_entry_type_id) recalculation status.

        For each combination, compares the latest is_current FACTORS job ID
        against the is_current DATA_ENTRIES/computed job ID.
        ``needs_recalculation`` is True when no recalculation job exists yet, or
        the last factor sync is more recent (higher serial PK) than the last
        recalculation.

        Args:
            year: The report year to scope the query.

        Returns:
            List of RecalculationStatusRow dicts, one per
            (module_type_id, data_entry_type_id) that has at least one
            qualifying FACTORS job.
        """
        # Sub-query: latest is_current FACTORS job per
        # (module_type_id, data_entry_type_id)
        # Excludes ERROR results so a failed factor sync never triggers recalculation.
        factor_jobs_sub = (
            select(
                col(DataIngestionJob.module_type_id).label("module_type_id"),
                col(DataIngestionJob.data_entry_type_id).label("data_entry_type_id"),
                func.max(col(DataIngestionJob.id)).label("max_factor_job_id"),
            )
            .where(
                col(DataIngestionJob.is_current).is_(True),
                col(DataIngestionJob.year) == year,
                col(DataIngestionJob.state) == IngestionState.FINISHED,
                col(DataIngestionJob.target_type) == TargetType.FACTORS,
                col(DataIngestionJob.result) != IngestionResult.ERROR,
                col(DataIngestionJob.data_entry_type_id).isnot(None),
            )
            .group_by(
                col(DataIngestionJob.module_type_id),
                col(DataIngestionJob.data_entry_type_id),
            )
            .subquery()
        )

        # Sub-query: is_current DATA_ENTRIES/computed job per
        # (module_type_id, data_entry_type_id)
        recalc_jobs_sub = (
            select(
                col(DataIngestionJob.module_type_id).label("module_type_id"),
                col(DataIngestionJob.data_entry_type_id).label("data_entry_type_id"),
                col(DataIngestionJob.id).label("recalc_job_id"),
                col(DataIngestionJob.result).label("recalc_job_result"),
            )
            .where(
                col(DataIngestionJob.is_current).is_(True),
                col(DataIngestionJob.year) == year,
                col(DataIngestionJob.target_type) == TargetType.DATA_ENTRIES,
                col(DataIngestionJob.ingestion_method) == IngestionMethod.computed,
                col(DataIngestionJob.data_entry_type_id).isnot(None),
            )
            .subquery()
        )

        # LEFT JOIN: factor combos left-join recalculation combos
        # SQLAlchemy/SQLModel `select()` stubs only define overloads up to 4
        # positional args; `.add_columns()` has no such arity limit.
        stmt = (
            select(
                factor_jobs_sub.c.module_type_id,
                factor_jobs_sub.c.data_entry_type_id,
                factor_jobs_sub.c.max_factor_job_id,
                recalc_jobs_sub.c.recalc_job_id,
            )
            .add_columns(
                recalc_jobs_sub.c.recalc_job_result,
            )
            .join(
                recalc_jobs_sub,
                and_(
                    factor_jobs_sub.c.module_type_id
                    == recalc_jobs_sub.c.module_type_id,
                    factor_jobs_sub.c.data_entry_type_id
                    == recalc_jobs_sub.c.data_entry_type_id,
                ),
                isouter=True,
            )
        )

        exec_result = await self.session.execute(stmt)
        rows = exec_result.all()

        # Fetch id + result + meta for factor jobs.  ``meta`` used to be
        # skipped here to avoid loading the JSON column; Issue #1591 needs
        # ``stats.errors`` (a plain int count) surfaced to the UI, and the
        # factor table is small (curated reference data, not per-row CSV
        # data), so loading meta for just these jobs stays cheap.
        factor_job_ids = [r.max_factor_job_id for r in rows]
        factor_job_result_by_id: dict[int, IngestionResult | None] = {}
        factor_job_error_count_by_id: dict[int, int | None] = {}
        if factor_job_ids:
            fj_stmt = select(
                col(DataIngestionJob.id),
                col(DataIngestionJob.result),
                col(DataIngestionJob.meta),
            ).where(col(DataIngestionJob.id).in_(factor_job_ids))
            fj_result = await self.session.execute(fj_stmt)
            for fj_row in fj_result.all():
                if fj_row.id is not None:
                    factor_job_result_by_id[fj_row.id] = fj_row.result
                    stats = (fj_row.meta or {}).get("stats") or {}
                    errors = stats.get("errors")
                    factor_job_error_count_by_id[fj_row.id] = (
                        errors if isinstance(errors, int) and errors > 0 else None
                    )

        status_rows: list[RecalculationStatusRow] = []
        for row in rows:
            needs_recalculation = (
                row.recalc_job_id is None
                or row.max_factor_job_id > row.recalc_job_id
                or row.recalc_job_result == IngestionResult.ERROR
            )
            status_rows.append(
                RecalculationStatusRow(
                    module_type_id=row.module_type_id,
                    data_entry_type_id=row.data_entry_type_id,
                    year=year,
                    needs_recalculation=needs_recalculation,
                    last_factor_job_id=row.max_factor_job_id,
                    last_factor_job_result=factor_job_result_by_id.get(
                        row.max_factor_job_id
                    ),
                    last_factor_job_error_count=factor_job_error_count_by_id.get(
                        row.max_factor_job_id
                    ),
                    last_recalculation_job_id=row.recalc_job_id,
                    last_recalculation_job_result=row.recalc_job_result,
                )
            )
        return status_rows

    async def find_stale_aggregations(
        self, threshold_minutes: int
    ) -> list[StaleStatsRow]:
        """Return one row per ``(module_type_id, year)`` whose aggregation is
        stale or missing.

        Plan 310-D Follow-up 1 (#1063) — backstop for passive monitoring of
        the aggregation pipeline.  The runner-driven chain surfaces failures
        interactively (badge + logs); this query catches the cases nobody is
        watching: stuck NOT_STARTED rows, last-run errors, slow-burn drift.

        Source-of-truth for "what should have an aggregation" is
        ``carbon_report_modules`` × ``carbon_reports.year`` (the modules
        themselves declare their own scope).  We LEFT JOIN to the latest
        ``job_type='aggregation'`` row per scope (``MAX(id)`` — within a
        scope, id ordering tracks chronological insertion since serial PKs
        are monotonically allocated).

        Classification (``why_stale``):

        - ``no_aggregation_ever`` — module exists but no aggregation row
          was ever inserted for that ``(module_type_id, year)``.
        - ``pending_aggregation_stuck`` — latest row is in a non-terminal
          state (NOT_STARTED / QUEUED / RUNNING).  The stuck-state runner
          sweeper handles RUNNING leases separately, but a NOT_STARTED row
          that never got picked up surfaces here.
        - ``last_aggregation_failed`` — latest row is FINISHED with
          ``result=ERROR``.
        - ``last_aggregation_too_old`` — latest row is FINISHED with
          ``result != ERROR`` but ``finished_at`` is older than the cutoff
          (or NULL).

        Successful, fresh aggregations (FINISHED, non-ERROR, finished_at
        within the window) are filtered out — they aren't stale.

        Args:
            threshold_minutes: How long since ``finished_at`` qualifies as
                "too old".  Caller is responsible for range-checking
                (``>= 1``).

        Returns:
            Unsorted list of stale entries.  The endpoint stamps the HTTP
            response shape; the repo stays Pydantic-free.
        """
        cutoff = datetime.now(UTC) - timedelta(minutes=threshold_minutes)

        # Latest aggregation row per (module_type_id, year), regardless of
        # state — pending rows must be visible alongside finished ones.
        latest_agg_sub = (
            select(
                col(DataIngestionJob.module_type_id).label("module_type_id"),
                col(DataIngestionJob.year).label("year"),
                func.max(col(DataIngestionJob.id)).label("latest_job_id"),
            )
            .where(
                col(DataIngestionJob.job_type) == "aggregation",
                col(DataIngestionJob.module_type_id).isnot(None),
                col(DataIngestionJob.year).isnot(None),
            )
            .group_by(
                col(DataIngestionJob.module_type_id),
                col(DataIngestionJob.year),
            )
            .subquery()
        )

        # Seed: distinct (module_type_id, factor year) the modules themselves
        # declare.  DISTINCT keeps the seed one row per scope even when many
        # units share the same scope.  A Simulator Plan seeds its
        # ``reference_year`` rather than its planning year (#2775) — seeding
        # the planning year invented a scope no aggregation can ever target,
        # which then reported as ``no_aggregation_ever`` forever.
        scopes_sub = (
            select(
                col(CarbonReportModule.module_type_id).label("module_type_id"),
                effective_factor_year_col().label("year"),
            )
            .join(
                CarbonReport,
                col(CarbonReportModule.carbon_report_id) == col(CarbonReport.id),
            )
            .distinct()
            .subquery()
        )

        # LEFT JOIN scopes → latest aggregation; rows with NULL latest_job_id
        # are the "no_aggregation_ever" bucket.
        stmt = select(
            scopes_sub.c.module_type_id,
            scopes_sub.c.year,
            latest_agg_sub.c.latest_job_id,
        ).join(
            latest_agg_sub,
            and_(
                scopes_sub.c.module_type_id == latest_agg_sub.c.module_type_id,
                scopes_sub.c.year == latest_agg_sub.c.year,
            ),
            isouter=True,
        )
        scope_rows = (await self.session.execute(stmt)).all()

        # Hydrate the latest job rows in one extra round-trip — only the
        # state/result/finished_at columns are needed for classification.
        latest_ids = [
            r.latest_job_id for r in scope_rows if r.latest_job_id is not None
        ]
        latest_jobs: dict[int, DataIngestionJob] = {}
        if latest_ids:
            jobs_stmt = select(DataIngestionJob).where(
                col(DataIngestionJob.id).in_(latest_ids)
            )
            jobs_result = await self.session.execute(jobs_stmt)
            for job in jobs_result.scalars().all():
                if job.id is not None:
                    latest_jobs[job.id] = job

        out: list[StaleStatsRow] = []
        for r in scope_rows:
            job = (
                latest_jobs.get(r.latest_job_id)
                if r.latest_job_id is not None
                else None
            )
            if job is None:
                out.append(
                    StaleStatsRow(
                        module_type_id=r.module_type_id,
                        year=r.year,
                        last_finished_aggregation_at=None,
                        why_stale="no_aggregation_ever",
                        last_aggregation_job_id=None,
                    )
                )
                continue

            if job.state != IngestionState.FINISHED:
                # NOT_STARTED / QUEUED / RUNNING — runner hasn't terminally
                # resolved this row yet.
                out.append(
                    StaleStatsRow(
                        module_type_id=r.module_type_id,
                        year=r.year,
                        last_finished_aggregation_at=None,
                        why_stale="pending_aggregation_stuck",
                        last_aggregation_job_id=job.id,
                    )
                )
                continue

            if job.result == IngestionResult.ERROR:
                out.append(
                    StaleStatsRow(
                        module_type_id=r.module_type_id,
                        year=r.year,
                        last_finished_aggregation_at=job.finished_at,
                        why_stale="last_aggregation_failed",
                        last_aggregation_job_id=job.id,
                    )
                )
                continue

            # FINISHED, non-ERROR — only stale if finished_at is missing or
            # older than the cutoff.  Fresh successes don't surface.
            if job.finished_at is None or job.finished_at < cutoff:
                out.append(
                    StaleStatsRow(
                        module_type_id=r.module_type_id,
                        year=r.year,
                        last_finished_aggregation_at=job.finished_at,
                        why_stale="last_aggregation_too_old",
                        last_aggregation_job_id=job.id,
                    )
                )

        return out

    async def list_module_type_year_scopes(
        self, year: int | None = None, module_type_id: int | None = None
    ) -> list[tuple[int, int]]:
        """Distinct ``(module_type_id, year)`` pairs that have at least one
        ``carbon_report_module``.

        Same seed query as ``find_stale_aggregations`` (source-of-truth for
        "what has stats"), without the staleness join — used by the admin
        recompute-stats trigger to fan out one full-recompute aggregation
        job per scope, regardless of whether the last aggregation looked
        fresh (a stats-shape change makes even a fresh row wrong).

        The scope year is the *factor* year (``effective_factor_year_col``),
        so a Simulator Plan report folds into its ``reference_year`` scope
        instead of raising a scope for its planning year (#2775). That keeps
        plans inside the jobs already dispatched for the baseline year — no
        extra scopes, and the factor-availability filter downstream asks
        about a year that actually has factors.
        """
        scope_year = effective_factor_year_col()
        stmt = (
            select(
                col(CarbonReportModule.module_type_id),
                scope_year,
            )
            .join(
                CarbonReport,
                col(CarbonReportModule.carbon_report_id) == col(CarbonReport.id),
            )
            .distinct()
        )
        if year is not None:
            stmt = stmt.where(scope_year == year)
        if module_type_id is not None:
            stmt = stmt.where(col(CarbonReportModule.module_type_id) == module_type_id)
        rows = (await self.session.execute(stmt)).all()
        return [(r[0], r[1]) for r in rows]

    async def filter_scopes_with_current_factors(
        self, scopes: list[tuple[int, int]]
    ) -> list[tuple[int, int]]:
        """Keep only ``(module_type_id, year)`` scopes with at least one
        successful, ``is_current`` FACTORS job.

        A scope with no reference/factor data uploaded has nothing to
        compute emissions against — ``aggregation_handler`` would just
        write zeroed-out stats. Same factor-availability lookup
        ``get_recalculation_status_by_year`` already uses, reused here so
        the admin recompute-stats trigger doesn't spend a job (and a
        pooled DB connection) on scopes that can't produce real numbers.

        **Simulator Explore is knowingly unreachable here** (#2775, decided).
        Its scope year is its creation year (``now.year``) while it prices
        against N-1, so it sits in a scope that usually has no factors and
        gets skipped. Plan was fixed because its factor year is a stored
        column (``reference_year``) the scope query can read; Explore's is
        derived from today's date plus ``users.provider`` and
        ``year_configurations``, with nothing stored to key on. Not worth the
        machinery: sandboxes are recreated on every "start exploration" with
        the previous ones deleted in the background (#2656) and their stats
        are NULL until edited, so a stats-shape change self-heals on the next
        exploration. Revisit only if Explore sandboxes gain a long lifespan
        or their stats start being read somewhere durable — see
        ``docs/src/implementation-plans/2775-recompute-stats-plan-reference-year.md``.
        """
        if not scopes:
            return []
        years = {scope_year for _module_type_id, scope_year in scopes}
        stmt = (
            select(
                col(DataIngestionJob.module_type_id),
                col(DataIngestionJob.year),
            )
            .where(
                col(DataIngestionJob.is_current).is_(True),
                col(DataIngestionJob.year).in_(years),
                col(DataIngestionJob.state) == IngestionState.FINISHED,
                col(DataIngestionJob.target_type) == TargetType.FACTORS,
                col(DataIngestionJob.result) != IngestionResult.ERROR,
            )
            .distinct()
        )
        rows = (await self.session.execute(stmt)).all()
        have_factors = {(r[0], r[1]) for r in rows}
        return [scope for scope in scopes if scope in have_factors]

    async def create_root_aggregation_job(
        self, module_type_id: int, year: int, provider: UserProvider
    ) -> int | None:
        """Dispatch a parentless, full-recompute ``aggregation`` job.

        Unlike the recalc-chained aggregation (``chain_job`` with
        ``AGGREGATION_DEDUP``), this has no ``affected_module_ids`` scoping
        in its ``meta.config``, so ``aggregation_handler`` recomputes every
        module in the ``(module_type_id, year)`` scope — what the admin
        recompute-stats trigger needs to backfill existing data after a
        stats-shape change.

        ``meta.config.skip_module_status_update`` tells ``aggregation_handler``
        not to bump each module back to IN_PROGRESS: this path re-derives
        stats from data that hasn't changed, so it shouldn't stale-out an
        operator's prior validation the way a real recalc (actual data
        change) should.

        Guarded by the same ``uq_aggregation_active`` partial unique index
        ``chain_job`` relies on: a pre-check skips the common case, and a
        losing concurrent INSERT's ``IntegrityError`` is treated as the same
        "already pending" no-op. Returns ``None`` on dedup skip, the new
        job's id otherwise.
        """
        existing = await self.session.execute(
            select(DataIngestionJob.id).where(
                col(DataIngestionJob.job_type) == "aggregation",
                col(DataIngestionJob.module_type_id) == module_type_id,
                col(DataIngestionJob.year) == year,
                col(DataIngestionJob.state).in_(
                    [
                        IngestionState.NOT_STARTED,
                        IngestionState.QUEUED,
                        IngestionState.RUNNING,
                    ]
                ),
            )
        )
        if existing.first() is not None:
            return None

        pipeline_id = uuid4()
        await self.ensure_pipeline_exists(
            pipeline_id,
            kind="aggregation",
            entity_type=EntityType.MODULE_PER_YEAR.value,
            ingestion_method=IngestionMethod.computed.value,
            module_type_id=module_type_id,
            year=year,
        )
        job = DataIngestionJob(
            job_type="aggregation",
            module_type_id=module_type_id,
            year=year,
            target_type=TargetType.DATA_ENTRIES,
            ingestion_method=IngestionMethod.computed,
            entity_type=EntityType.MODULE_PER_YEAR,
            state=IngestionState.NOT_STARTED,
            is_current=False,
            provider=provider,
            pipeline_id=pipeline_id,
            run_after=None,
            meta={
                "config": {
                    "skip_module_status_update": True,
                    # #2775 — reach Simulator Plan reports baselined on this
                    # year; their own year is a planning year that no scope
                    # targets. Recalc-chained aggregations don't set this.
                    "include_reference_year_reports": True,
                }
            },
        )
        try:
            created = await self.create_ingestion_job(job)
        except IntegrityError:
            await self.session.rollback()
            return None
        await self.session.commit()
        return created.id


class RecalculationStatusRow(TypedDict):
    """Lightweight status row returned by get_recalculation_status_by_year."""

    module_type_id: int
    data_entry_type_id: int
    year: int
    needs_recalculation: bool
    last_factor_job_id: int | None
    last_factor_job_result: IngestionResult | None
    last_factor_job_error_count: int | None
    last_recalculation_job_id: int | None
    last_recalculation_job_result: IngestionResult | None


WhyStaleLiteral = Literal[
    "no_aggregation_ever",
    "last_aggregation_failed",
    "last_aggregation_too_old",
    "pending_aggregation_stuck",
]


class StaleStatsRow(TypedDict):
    """Lightweight stale-aggregation row returned by ``find_stale_aggregations``.

    Mirrors the ``StaleStatsEntry`` Pydantic schema in ``api/v1/data_sync.py``;
    the repo stays Pydantic-free so unit tests don't need the FastAPI stack.
    """

    module_type_id: int
    year: int
    last_finished_aggregation_at: datetime | None
    why_stale: WhyStaleLiteral
    last_aggregation_job_id: int | None


class PipelineGroup(TypedDict):
    """One pipeline returned by ``list_pipelines_paginated`` (#1234).

    ``jobs`` are the raw ORM rows (id-ascending) so the endpoint can run
    ``compute_pipeline_progress`` on them and project the meta allow-list
    at serialization.  ``is_orphan`` flags a ``pipeline_id IS NULL``
    parent that failed before fan-out (rendered as a pipeline-of-one).
    ``pipeline`` is the matching ``pipelines`` row when one exists — the
    Phase-3 read-flip (#1236) reads ``status`` from it for authoritative
    done/has_error; ``None`` for orphans.
    """

    pipeline_id: UUID | None
    is_orphan: bool
    jobs: list[DataIngestionJob]
    pipeline: Pipeline | None
