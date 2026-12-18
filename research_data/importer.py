"""Offline loader. A refresh requires an explicit provider callback."""
from dataclasses import dataclass, field
import csv
import io
from datetime import datetime, timezone
from pathlib import Path
import json
import re
import time
from typing import Callable, Iterable

from .database import connect
from .validator import CONTRACTS, Invalid, validate


@dataclass(frozen=True)
class Source:
    provider: str
    name: str
    target: str
    parser: Callable[[bytes], Iterable[dict | list[dict]]]
    version: str
    path: Path | None = None
    params: dict = field(default_factory=dict)
    encoding: str = "utf-8"
    media: str = "text/csv"
    fetch: Callable[[], bytes] | None = None
    expected_rows: int | None = None
    retained: bool = False


@dataclass(frozen=True)
class Request:
    primary: Source
    fallbacks: tuple[Source, ...] = ()
    allow_empty: bool = False


@dataclass(frozen=True)
class Result:
    run_id: int
    snapshot_id: int
    assets: int
    rows: int
    facts: int


class LoadError(RuntimeError):
    def __init__(self, run_id, code):
        self.run_id = run_id
        self.code = code
        super().__init__(f"Run {run_id} failed ({code})")


def csv_parser(columns, convert, *, encoding="utf-8-sig"):
    """Return a strict parser with a provider-supplied row mapping."""
    def parse(payload):
        with io.TextIOWrapper(io.BytesIO(payload), encoding=encoding, newline="") as text:
            rows = csv.reader(text, strict=True)
            if next(rows, None) != list(columns):
                raise Invalid("unexpected_header")
            for row in rows:
                if len(row) != len(columns):
                    raise Invalid("wrong_column_count")
                yield convert(dict(zip(columns, row)))
    return parse


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def metadata(source):
    # Credentials belong only inside the fetch callback. Accept identifiers, never URLs.
    if source.target not in CONTRACTS:
        raise Invalid("unknown_target")
    for value, width in [(source.provider, 40), (source.name, 300), (source.version, 80),
                         (source.encoding, 40), (source.media, 100)]:
        if not isinstance(value, str) or len(value) > width or not re.fullmatch(r"[\w./:+-]+", value, re.ASCII) or "://" in value:
            raise Invalid("invalid_metadata")
    for key, value in source.params.items():
        if not re.fullmatch("[a-zA-Z0-9_]+", key) or re.search(
                "key|pass|auth|secret|token|credential|cookie|header|email|signature", key, re.I):
            raise Invalid("private_parameter")
        if type(value) not in (int, bool, str) or not re.fullmatch(r"[A-Za-z0-9_.,* -]{1,300}", str(value)):
            raise Invalid("invalid_parameter")
    return source.provider, source.name, encode(source.params)


def acquire(source, mode):
    if mode == "cache":
        if source.path is None:
            raise Invalid("cache_path_required")
        return source.path.read_bytes(), None
    if source.fetch is None:
        raise Invalid("refresh_callback_required")
    for retry in range(3):
        try:
            payload = source.fetch()
            if not isinstance(payload, bytes):
                raise Invalid("expected_bytes")
            received = None if source.retained else datetime.now(timezone.utc).replace(tzinfo=None)
            return payload, received
        except (TimeoutError, ConnectionError):
            if retry == 2:
                raise
            time.sleep(0.25 * 2**retry)


def abandon(run_id):
    """Mark an interrupted attempt failed before a fresh retry."""
    with connect() as db:
        db.execute("EXEC ingest.fail_run ?,NULL,NULL,'interrupted'", run_id)


def ingest(requests, *, revision, mode="cache", batch_size=500):
    with connect() as db:
        return load(db, requests, revision=revision, mode=mode, batch_size=batch_size)


def load(db, requests, *, revision, mode="cache", batch_size=500,
         expected_parent=None, check_staged=None, revisions=None):
    """Use a dedicated autocommit connection. Each call extends the latest sealed snapshot."""
    if not db.autocommit or db.execute("SELECT @@TRANCOUNT").fetchval():
        raise ValueError("Use a dedicated connection outside any transaction")
    requests = tuple(requests)
    if not requests or mode not in ("cache", "refresh") or not 1 <= batch_size <= 5000:
        raise ValueError("Invalid ingestion options")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", revision):
        raise ValueError("Invalid revision identifier")
    parent = db.execute("SELECT MAX(snapshot_id) FROM ingest.snapshot WHERE sealed_utc IS NOT NULL").fetchval()
    if expected_parent is not None and parent != expected_parent:
        raise Invalid("parent_changed")
    run = db.execute("EXEC ingest.begin_run ?,?", mode, revision).fetchval()
    assets, choices, seen = [], [], {}
    asset = row_no = None
    phase = "acquisition"

    def prepare(src):
        nonlocal asset, row_no, phase
        phase, asset, row_no = "acquisition", None, None
        key = metadata(src)
        if key in seen:
            previous, entry = seen[key]
            if previous != src:
                raise Invalid("conflicting_input")
            return entry
        payload, received = prefetched if src is selected_source else acquire(src, mode)
        input_id, asset = db.execute("EXEC ingest.capture ?,?,?,?,?,?,?",
                                     run, *key, payload, src.media, received).fetchone()
        phase = "parse"
        batch, count, facts = [], 0, 0

        def flush():
            db.execute("EXEC ingest.stage_batch ?,?,?,?", run, asset, count-len(batch), encode(batch))
            batch.clear()

        records = iter(src.parser(payload))
        while True:
            row_no = count + 1
            try:
                record = next(records)
            except StopIteration:
                row_no = None
                break
            count += 1
            group = record if isinstance(record, list) else [record]
            if not group:
                raise Invalid("empty_record")
            batch.append([validate(src.target, f) for f in group])
            facts += len(group)
            if len(batch) == batch_size:
                flush()
            row_no = None
        if batch:
            flush()
        if src.expected_rows is not None and count != src.expected_rows:
            raise Invalid("row_count")
        assets.append(dict(asset=asset, target=src.target, parser=src.version,
                           encoding=src.encoding, n=count, facts=facts))
        entry = input_id, asset, count
        seen[key] = src, entry
        return entry

    selected_source = None
    try:
        if revisions is not None:
            if len(requests)!=1 or mode!="refresh" or parent!=revisions.row.snapshot_id:
                raise Invalid("invalid_revision_scope")
            db.execute("EXEC ingest.monitor_attempt ?,?,?",run,parent,revisions.row.requested_id)
            selected_source = (requests[0].fallbacks or (requests[0].primary,))[-1]
            prefetched = acquire(selected_source, mode)
            if revisions.identical(selected_source.version, prefetched[0]):
                phase = "publication"
                db.execute("BEGIN TRANSACTION")
                revisions.reuse(db,run,prefetched[1])
                db.execute("COMMIT TRANSACTION")
                return Result(run,parent,1,0,0)
        for request in requests:
            requested, selected, count = prepare(request.primary)
            chain = [selected]
            for alternative in request.fallbacks:
                if count:
                    break
                if alternative.target != request.primary.target:
                    raise Invalid("fallback_target")
                _, selected, count = prepare(alternative)
                if selected in chain:
                    raise Invalid("fallback_cycle")
                chain.append(selected)
            if not count and not request.allow_empty:
                raise Invalid("empty_required_input")
            if len(encode(chain)) > 500:
                raise Invalid("fallback_chain_length")
            choices.append(dict(requested=requested, asset=selected, chain=encode(chain),
                                allow_empty=request.allow_empty))
        if check_staged is not None:
            phase, row_no = "validation", None
            check_staged(db, run, parent)
        phase, asset, row_no = "publication", None, None
        plan = encode(dict(assets=assets, choices=choices, required=len(requests)))
        if revisions is not None:
            db.execute("BEGIN TRANSACTION")
        snapshot = db.execute("EXEC ingest.publish_run ?,?,?", run, parent, plan).fetchval()
        if revisions is not None:
            revisions.record(db,run,snapshot)
            db.execute("COMMIT TRANSACTION")
        return Result(run, snapshot, len(assets), sum(a["n"] for a in assets), sum(a["facts"] for a in assets))
    except BaseException as exc:
        code = str(exc) if isinstance(exc, Invalid) and re.fullmatch("[a-z_]{1,48}", str(exc)) else phase
        if phase == "publication" and "(51102)" in str(exc):
            code = "parent_changed"
        db.execute("IF XACT_STATE()<>0 ROLLBACK TRANSACTION")
        db.execute("EXEC ingest.fail_run ?,?,?,?", run, asset, row_no, code)
        if not isinstance(exc, Exception):
            raise
        raise LoadError(run, code) from None
