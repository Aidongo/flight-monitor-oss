"""Transactional prices, independent baselines, and durable notification outbox."""
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .model import comparison_config, canonical, iso, make_jobs, normalize_config, route_key, utcnow
from .contracts import source_label, price_description, TripConflict
from .route_validation_repository import RouteValidationRepository


class SQLitePriceRepository(RouteValidationRepository):
    def __init__(self, path, data_source="jipiao"):
        self.path = Path(path)
        self.data_source = data_source
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS trips (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, config TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'paused', revision INTEGER NOT NULL DEFAULT 1,
                    next_run_at TEXT, last_run_at TEXT, last_error TEXT, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, trip_id TEXT NOT NULL, revision INTEGER NOT NULL,
                    started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL,
                    job_total INTEGER NOT NULL, job_done INTEGER NOT NULL DEFAULT 0,
                    low_count INTEGER NOT NULL DEFAULT 0, error_count INTEGER NOT NULL DEFAULT 0);
                CREATE UNIQUE INDEX IF NOT EXISTS one_running_trip ON runs(trip_id)
                    WHERE status IN ('running', 'cancelling');
                CREATE TABLE IF NOT EXISTS observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, trip_id TEXT NOT NULL,
                    revision INTEGER NOT NULL, unit_key TEXT NOT NULL, job TEXT NOT NULL,
                    status TEXT NOT NULL, price_minor INTEGER, quote TEXT, flights TEXT NOT NULL,
                    coverage TEXT NOT NULL, error TEXT, observed_at TEXT NOT NULL, event TEXT, raw TEXT,
                    UNIQUE(run_id, unit_key));
                CREATE INDEX IF NOT EXISTS observation_unit ON observations(trip_id, revision, unit_key, id);
                CREATE TABLE IF NOT EXISTS best (
                    trip_id TEXT NOT NULL, revision INTEGER NOT NULL, unit_key TEXT NOT NULL,
                    price_minor INTEGER NOT NULL, quote TEXT NOT NULL, first_seen_at TEXT NOT NULL,
                    PRIMARY KEY(trip_id, revision, unit_key));
                CREATE TABLE IF NOT EXISTS notifications (
                    id TEXT PRIMARY KEY, run_id TEXT NOT NULL UNIQUE, trip_id TEXT NOT NULL,
                    payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
                    next_attempt_at TEXT, submitted_at TEXT, error TEXT);
                CREATE TABLE IF NOT EXISTS trip_revisions (
                    trip_id TEXT NOT NULL, revision INTEGER NOT NULL, title TEXT NOT NULL,
                    config TEXT NOT NULL, data_source TEXT NOT NULL, created_at TEXT NOT NULL,
                    PRIMARY KEY(trip_id, revision));
                CREATE TABLE IF NOT EXISTS route_validations (
                    id TEXT PRIMARY KEY, trip_id TEXT NOT NULL, revision INTEGER NOT NULL,
                    config_hash TEXT NOT NULL, source_signature TEXT, status TEXT NOT NULL,
                    started_at TEXT NOT NULL, finished_at TEXT, result TEXT NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS one_validating_trip ON route_validations(trip_id) WHERE status='running';
            """)
            if "raw" not in {r[1] for r in db.execute("PRAGMA table_info(observations)")}:
                db.execute("ALTER TABLE observations ADD COLUMN raw TEXT")
            if "metadata" not in {r[1] for r in db.execute("PRAGMA table_info(observations)")}:
                db.execute("ALTER TABLE observations ADD COLUMN metadata TEXT")
            if "deleted_at" not in {r[1] for r in db.execute("PRAGMA table_info(trips)")}:
                db.execute("ALTER TABLE trips ADD COLUMN deleted_at TEXT")
            for trip in db.execute("SELECT * FROM trips WHERE deleted_at IS NULL").fetchall():
                self._archive_revision(db, trip)
        os.chmod(self.path, 0o600)

    @staticmethod
    def _archive_revision(db, trip):
        source = json.loads(trip["config"]).get("data_source", "legacy")
        db.execute("INSERT INTO trip_revisions VALUES(?,?,?,?,?,?) ON CONFLICT(trip_id,revision) DO UPDATE SET title=excluded.title,config=excluded.config", (trip["id"], trip["revision"], trip["title"], trip["config"], source, iso()))

    def use_data_source(self, source):
        """Switch the live dependency, preserving every historical namespace."""
        import re
        if not isinstance(source, str) or not re.fullmatch(r"[a-z][a-z0-9_:-]{0,63}", source):
            raise ValueError("数据源无效")
        changed = 0
        with self.db(True) as db:
            if db.execute("SELECT 1 FROM runs WHERE status IN ('running','cancelling')").fetchone():
                raise ValueError("请先结束旧数据源查询再切换")
            if db.execute("SELECT 1 FROM route_validations WHERE status='running'").fetchone():
                raise TripConflict("请先结束航线验证再切换报价来源")
            for trip in db.execute("SELECT * FROM trips WHERE deleted_at IS NULL").fetchall():
                config = json.loads(trip["config"])
                if config.get("data_source", "legacy") == source:
                    continue
                self._archive_revision(db, trip)
                config["data_source"] = source
                status = trip["status"]
                error = None
                db.execute("UPDATE trips SET config=?,revision=revision+1,last_error=?,last_run_at=NULL,status=?,next_run_at=? WHERE id=?", (canonical(config), error, status, iso() if status == "active" else None, trip["id"]))
                updated = db.execute("SELECT * FROM trips WHERE id=?", (trip["id"],)).fetchone()
                self._archive_revision(db, updated)
                db.execute("UPDATE notifications SET status='superseded',next_attempt_at=NULL,error='数据源已切换，旧来源的待推送事件仅保留记录' WHERE trip_id=? AND status IN ('pending','failed')", (trip["id"],))
                changed += 1
        self.data_source = source
        return changed

    @contextmanager
    def db(self, immediate=False):
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA busy_timeout=30000")
        try:
            if immediate:
                connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def trip_row(row):
        if row is None:
            raise ValueError("行程不存在")
        result = dict(row)
        result["config"] = json.loads(result["config"])
        result["data_source"] = result["config"].get("data_source", "legacy")
        result["bucket_count"] = len(make_jobs(result["config"], include_expired=True))
        jobs = make_jobs(result["config"])
        result["requests_per_cycle"] = len({route_key(job) for job in jobs})
        result["estimated_requests_per_day"] = result["requests_per_cycle"] * 24
        return result

    def get_trip(self, trip_id):
        with self.db() as db:
            trip = self.trip_row(db.execute("SELECT * FROM trips WHERE id=? AND deleted_at IS NULL", (trip_id,)).fetchone())
            latest = db.execute("SELECT * FROM runs WHERE trip_id=? AND revision=? ORDER BY started_at DESC, rowid DESC LIMIT 1", (trip_id, trip["revision"])).fetchone()
            trip["latest_run"] = dict(latest) if latest else None
            trip["running"] = bool(db.execute("SELECT 1 FROM runs WHERE trip_id=? AND status IN ('running','cancelling')", (trip_id,)).fetchone())
            historical = db.execute("SELECT COUNT(*) FROM best WHERE trip_id=? AND revision=?", (trip_id, trip["revision"])).fetchone()[0]
            low_count = db.execute("SELECT COUNT(*) FROM observations WHERE trip_id=? AND revision=? AND event IS NOT NULL", (trip_id, trip["revision"])).fetchone()[0]
            trip["summary"] = {"historical_count": historical, "new_low_count": low_count}
            trip["summary"].update(self.price_summary(db, trip))
            if latest:
                trip["latest_run"] = self.run_summary(db, latest)
            trip["route_validation"] = self._route_validation(db, trip)
            return trip

    @staticmethod
    def decorate_quote(value):
        if value is None:
            return None
        result = dict(value)
        result["provider_label"] = source_label(result)
        result["price_basis_label"] = price_description(result)
        return result

    def run_summary(self, db, run):
        result = dict(run)
        rows = db.execute("SELECT status,price_minor,metadata,raw FROM observations WHERE run_id=?", (run["id"],)).fetchall()
        result.update(processed_count=run["job_done"], quote_count=sum(r["price_minor"] is not None for r in rows),
                      pending_count=sum(r["status"] == "partial" and r["price_minor"] is not None for r in rows),
                      failed_count=sum(r["status"] in ("failed", "needs_login") for r in rows))
        result["uncovered_count"] = len(rows) - result["quote_count"]
        result["fallback_count"] = 0
        for row in rows:
            try:
                value = json.loads(row["metadata"] or row["raw"] or "{}")
                if isinstance(value, dict) and value.get("provider_routing", {}).get("switched"):
                    result["fallback_count"] += 1
            except (ValueError, TypeError, AttributeError):
                pass
        return result

    def price_summary(self, db, trip):
        observations = {r["unit_key"]: r for r in db.execute(
            "SELECT * FROM observations WHERE trip_id=? AND revision=? AND id IN (SELECT MAX(id) FROM observations WHERE trip_id=? AND revision=? GROUP BY unit_key)",
            (trip["id"], trip["revision"], trip["id"], trip["revision"]))}
        best = {r["unit_key"]: r for r in db.execute("SELECT * FROM best WHERE trip_id=? AND revision=?", (trip["id"], trip["revision"]))}
        jobs = make_jobs(trip["config"], include_expired=True)
        active_keys = {j["key"] for j in make_jobs(trip["config"])}
        legs = []
        for index, leg in enumerate(trip["config"]["legs"]):
            keys = {j["key"] for j in jobs if j["leg_index"] == index}
            current = [observations[k] for k in keys & active_keys if k in observations and observations[k]["price_minor"] is not None]
            history = [best[k] for k in keys if k in best]
            recent = min(current, key=lambda r: r["price_minor"]) if current else None
            low = min(history, key=lambda r: r["price_minor"]) if history else None
            legs.append({"leg_index": index, "label": leg["label"], "current_min_price_minor": recent["price_minor"] if recent else None,
                         "historical_min_price_minor": low["price_minor"] if low else None,
                         "observed_at": recent["observed_at"] if recent else None,
                         "quote": self.decorate_quote(json.loads(recent["quote"])) if recent else None,
                         "historical_quote": self.decorate_quote(json.loads(low["quote"])) if low else None,
                         "expired": not bool(keys & active_keys)})
        return {"leg_prices": legs, "active_bucket_count": len(active_keys)}

    def preview_change(self, config, trip_id=None):
        if not trip_id:
            return {"changes_comparison": False, "changes_labels": False, "will_pause": False, "new_baseline": False}
        original = self.get_trip(trip_id)["config"]
        changed = comparison_config(original) != comparison_config(config)
        return {"changes_comparison": changed, "changes_labels": not changed and canonical(original) != canonical(config),
                "will_pause": changed, "new_baseline": changed}

    def list_trips(self):
        with self.db() as db:
            ids = [r[0] for r in db.execute("SELECT id FROM trips WHERE deleted_at IS NULL ORDER BY created_at DESC")]
        trips = []
        for trip_id in ids:
            try:
                trips.append(self.get_trip(trip_id))
            except ValueError:
                # Ignore only deletion races, not malformed configuration or read errors.
                with self.db() as db:
                    deleted = db.execute("SELECT deleted_at FROM trips WHERE id=?", (trip_id,)).fetchone()
                if not deleted or not deleted["deleted_at"]:
                    raise
        return trips

    def list_deleted_trips(self):
        with self.db() as db:
            return [self.trip_row(row) for row in db.execute("SELECT * FROM trips WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC,created_at DESC")]

    def delete_trip(self, trip_id):
        with self.db(True) as db:
            trip = db.execute("SELECT * FROM trips WHERE id=?", (trip_id,)).fetchone()
            if not trip:
                raise ValueError("行程不存在")
            if trip["deleted_at"]:
                return {"id": trip_id, "deleted": True, "deleted_at": trip["deleted_at"]}
            if self._validation_busy(db, trip_id):
                raise TripConflict("航线正在验证，请等待验证结束后删除")
            if db.execute("SELECT 1 FROM runs WHERE trip_id=? AND status IN ('running','cancelling')", (trip_id,)).fetchone():
                raise TripConflict("行程正在询价，请等待本轮结束后删除")
            if db.execute("SELECT 1 FROM notifications WHERE trip_id=? AND status='submitting'", (trip_id,)).fetchone():
                raise TripConflict("该行程的通知正在提交，请稍后再删除")
            deleted_at = iso()
            db.execute("UPDATE trips SET deleted_at=?,status='stopped',next_run_at=NULL WHERE id=?", (deleted_at, trip_id))
            db.execute("UPDATE notifications SET status='superseded',next_attempt_at=NULL,error='行程已删除，取消后续推送' WHERE trip_id=? AND status IN ('pending','failed')", (trip_id,))
            return {"id": trip_id, "deleted": True, "deleted_at": deleted_at}

    def restore_trip(self, trip_id):
        with self.db(True) as db:
            trip = db.execute("SELECT * FROM trips WHERE id=?", (trip_id,)).fetchone()
            if not trip:
                raise ValueError("行程不存在")
            if trip["deleted_at"]:
                config = json.loads(trip["config"])
                changed_source = config.get("data_source", "legacy") != self.data_source
                if changed_source:
                    config["data_source"] = self.data_source
                db.execute("UPDATE trips SET deleted_at=NULL,status='paused',next_run_at=NULL,config=?,revision=revision+?,last_run_at=CASE WHEN ? THEN NULL ELSE last_run_at END WHERE id=?", (canonical(config), int(changed_source), int(changed_source), trip_id))
                self._archive_revision(db, db.execute("SELECT * FROM trips WHERE id=?", (trip_id,)).fetchone())
        return self.get_trip(trip_id)

    def save_trip(self, payload, trip_id=None, start=False):
        config = normalize_config({**payload, "data_source": self.data_source})
        title = str(payload.get("title") or "机票监控").strip()[:100]
        trip_id = trip_id or str(uuid.uuid4())
        with self.db(True) as db:
            previous = db.execute("SELECT * FROM trips WHERE id=?", (trip_id,)).fetchone()
            if previous:
                if previous["deleted_at"]:
                    raise ValueError("行程已删除，请先恢复后再编辑")
                if self._validation_busy(db, trip_id):
                    raise TripConflict("航线正在验证，请等待验证结束后编辑")
                if db.execute("SELECT 1 FROM runs WHERE trip_id=? AND status IN ('running','cancelling')", (trip_id,)).fetchone():
                    raise ValueError("查询进行中，请等待本轮结束再修改配置")
                changed = comparison_config(json.loads(previous["config"])) != comparison_config(config)
                if start:
                    self._assert_route_validated(db, {**dict(previous), "config": config, "revision": previous["revision"] + int(changed)})
                self._archive_revision(db, previous)
                status = "active" if start else "paused" if changed else previous["status"]
                next_run = iso() if start else None if changed else previous["next_run_at"]
                db.execute("UPDATE trips SET title=?,config=?,revision=revision+?,last_error=NULL,status=?,next_run_at=?,last_run_at=? WHERE id=?", (title, canonical(config), int(changed), status, next_run, None if changed else previous["last_run_at"], trip_id))
                if changed:
                    db.execute("UPDATE notifications SET status='superseded',next_attempt_at=NULL,error='配置已改变，旧配置的待推送事件仅保留记录' WHERE trip_id=? AND status IN ('pending','failed')", (trip_id,))
            else:
                if start and self.validation_required:
                    raise TripConflict("请先保存行程并验证航线；验证通过后才能启用监控")
                db.execute("INSERT INTO trips(id,title,config,status,next_run_at,created_at) VALUES(?,?,?,?,?,?)", (trip_id, title, canonical(config), "active" if start else "paused", iso() if start else None, iso()))
            self._archive_revision(db, db.execute("SELECT * FROM trips WHERE id=?", (trip_id,)).fetchone())
        return self.get_trip(trip_id)

    def change_status(self, trip_id, status):
        if status not in ("active", "paused", "stopped", "completed"):
            raise ValueError("行程状态无效")
        with self.db(True) as db:
            trip = db.execute("SELECT * FROM trips WHERE id=?", (trip_id,)).fetchone()
            if not trip:
                raise ValueError("行程不存在")
            if trip["deleted_at"]:
                raise ValueError("行程已删除，请先恢复")
            if status == "active":
                self._assert_route_validated(db, trip)
            running = db.execute("SELECT status FROM runs WHERE trip_id=? AND status IN ('running','cancelling')", (trip_id,)).fetchone()
            next_run = (trip["next_run_at"] if running and running["status"] == "running" else iso()) if status == "active" else None
            db.execute("UPDATE trips SET status=?,next_run_at=? WHERE id=?", (status, next_run, trip_id))
            if status != "active":
                db.execute("UPDATE runs SET status='cancelling' WHERE trip_id=? AND status='running'", (trip_id,))
        return self.get_trip(trip_id)

    def due_trips(self):
        with self.db() as db:
            return [r[0] for r in db.execute("SELECT id FROM trips WHERE deleted_at IS NULL AND status='active' AND (next_run_at IS NULL OR next_run_at<=?) AND NOT EXISTS (SELECT 1 FROM runs WHERE runs.trip_id=trips.id AND runs.status IN ('running','cancelling')) AND NOT EXISTS (SELECT 1 FROM route_validations v WHERE v.trip_id=trips.id AND v.status='running') ORDER BY next_run_at", (iso(),))]

    def set_trip_error(self, trip_id, error):
        with self.db(True) as db:
            db.execute("UPDATE trips SET last_error=? WHERE id=?", (str(error)[:1000], trip_id))

    def start_run(self, trip_id, job_total):
        run_id, started = str(uuid.uuid4()), iso()
        with self.db(True) as db:
            trip = db.execute("SELECT * FROM trips WHERE id=?", (trip_id,)).fetchone()
            if trip is None:
                raise ValueError("行程不存在")
            if trip["deleted_at"]:
                raise ValueError("行程已删除，不再执行询价")
            if self._validation_busy(db, trip_id):
                raise TripConflict("航线正在验证，请等待验证结束后询价")
            self._assert_route_validated(db, trip)
            if db.execute("SELECT 1 FROM runs WHERE trip_id=? AND status IN ('running','cancelling')", (trip_id,)).fetchone():
                raise ValueError("本行程上一轮查询尚未结束")
            db.execute("INSERT INTO runs(id,trip_id,revision,started_at,status,job_total) VALUES(?,?,?,?,'running',?)", (run_id, trip_id, trip["revision"], started, job_total))
            db.execute("UPDATE trips SET last_run_at=?,next_run_at=?,last_error=NULL WHERE id=?", (started, iso(utcnow() + timedelta(hours=1)), trip_id))
        return {"id": run_id, "trip_id": trip_id, "revision": trip["revision"], "job_total": job_total}

    def run_is_active(self, run_id):
        with self.db() as db:
            row = db.execute("SELECT r.status,r.revision,t.revision AS current_revision FROM runs r JOIN trips t ON r.trip_id=t.id WHERE r.id=?", (run_id,)).fetchone()
            return bool(row and row["status"] == "running" and row["revision"] == row["current_revision"])

    def commit_observation(self, run_id, job, observation, decide):
        """Persist a prepared observation and decision inside one SQLite transaction."""
        with self.db(True) as db:
            run = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            if not run or run["status"] != "running":
                return None
            if db.execute("SELECT 1 FROM observations WHERE run_id=? AND unit_key=?", (run_id, job["key"])).fetchone():
                return None
            timestamp = iso()
            previous = db.execute("SELECT * FROM best WHERE trip_id=? AND revision=? AND unit_key=?", (run["trip_id"], run["revision"], job["key"])).fetchone()
            old = {"price_minor": previous["price_minor"], "quote": json.loads(previous["quote"])} if previous else None
            quote = observation.selected
            decision = decide(old, job, quote, timestamp)
            if decision.get("error"):
                observation.status, observation.error = "failed", decision["error"]
                observation.selected, observation.quotes = None, []
                quote = None
            price = quote["price_minor"] if quote else None
            event = decision.get("event")
            if decision["update_best"]:
                db.execute("INSERT OR REPLACE INTO best VALUES(?,?,?,?,?,?)", (run["trip_id"], run["revision"], job["key"], price, canonical(quote), timestamp))
            db.execute("INSERT INTO observations(run_id,trip_id,revision,unit_key,job,status,price_minor,quote,flights,coverage,error,observed_at,event,raw,metadata) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (run_id, run["trip_id"], run["revision"], job["key"], canonical(job), observation.status, price, canonical(quote) if quote else None, canonical(observation.quotes), observation.coverage, observation.error, timestamp, canonical(event) if event else None, observation.raw, canonical(observation.metadata)))
            db.execute("UPDATE runs SET job_done=job_done+1,low_count=low_count+?,error_count=error_count+? WHERE id=?", (int(event is not None), int(observation.status in ("failed", "needs_login")), run_id))
            return event

    def _queue_events(self, db, run_id):
        run = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        events = [json.loads(r[0]) for r in db.execute("SELECT event FROM observations WHERE run_id=? AND event IS NOT NULL ORDER BY id", (run_id,))]
        if events:
            title = db.execute("SELECT title FROM trips WHERE id=?", (run["trip_id"],)).fetchone()[0]
            snapshot = db.execute("SELECT data_source FROM trip_revisions WHERE trip_id=? AND revision=?", (run["trip_id"], run["revision"])).fetchone()
            payload = {"title": "机票出现历史新低", "trip_title": title, "trip_id": run["trip_id"], "revision": run["revision"],
                       "data_source": snapshot["data_source"] if snapshot else None, "events": events}
            db.execute("INSERT OR IGNORE INTO notifications(id,run_id,trip_id,payload,status,created_at,next_attempt_at) VALUES(?,?,?,?,'pending',?,?)", (str(uuid.uuid4()), run_id, run["trip_id"], canonical(payload), iso(), iso()))

    def finish_run(self, run_id, error=None):
        with self.db(True) as db:
            run = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            if not run:
                return
            if run["status"] == "cancelling":
                status = "cancelled"
            elif run["job_done"] == run["job_total"] and run["job_done"] and not db.execute("SELECT 1 FROM observations WHERE run_id=? AND status<>'unsupported'", (run_id,)).fetchone():
                status = "unsupported"
            elif error or (run["job_done"] and run["error_count"] == run["job_done"]):
                status = "failed"
            elif run["error_count"] or run["job_done"] < run["job_total"] or db.execute("SELECT 1 FROM observations WHERE run_id=? AND status IN ('partial','unsupported')", (run_id,)).fetchone():
                status = "partial"
            else:
                status = "completed"
            db.execute("UPDATE runs SET status=?,finished_at=? WHERE id=?", (status, iso(), run_id))
            errors = [r[0] for r in db.execute("SELECT DISTINCT error FROM observations WHERE run_id=? AND error<>'' AND status IN ('failed','needs_login','unsupported','partial') LIMIT 3", (run_id,))]
            message = str(error)[:1000] if error else "；".join(errors)[:1000] if errors else ("部分查询失败，请查看记录" if run["error_count"] else None)
            db.execute("UPDATE trips SET last_error=? WHERE id=?", (message, run["trip_id"]))
            self._queue_events(db, run_id)

    def recover_interrupted(self):
        self.recover_route_validations()
        with self.db(True) as db:
            db.execute("UPDATE notifications SET status='unconfirmed',error='后台在通知提交期间退出；为避免重复，不自动重发' WHERE status='submitting'")
            ids = [r[0] for r in db.execute("SELECT id FROM runs WHERE status IN ('running','cancelling')")]
            for run_id in ids:
                db.execute("UPDATE runs SET status='interrupted',finished_at=? WHERE id=?", (iso(), run_id))
                self._queue_events(db, run_id)

    @classmethod
    def observation_row(cls, row):
        result = {"job": json.loads(row["job"]), "status": row["status"], "price_minor": row["price_minor"], "quote": json.loads(row["quote"]) if row["quote"] else None, "flights": json.loads(row["flights"]), "coverage": row["coverage"], "error": row["error"], "observed_at": row["observed_at"]}
        try:
            metadata = json.loads((row["metadata"] if "metadata" in row.keys() else None) or row["raw"] or "{}")
            if isinstance(metadata, dict):
                result["provider_status"] = metadata.get("providers", [])
                result["route_date_minimum_candidates"] = metadata.get("route_date_minimum_candidates", [])
                result["provider_routing"] = metadata.get("provider_routing")
        except (ValueError, TypeError):
            pass
        result["quote"] = cls.decorate_quote(result["quote"])
        result["flights"] = [cls.decorate_quote(q) for q in result["flights"]]
        result.update(id=row["id"], run_id=row["run_id"], revision=row["revision"])
        return result

    def detail(self, trip_id, revision=None):
        trip = self.get_trip(trip_id)
        current_revision = trip["revision"]
        rows = []
        with self.db() as db:
            revisions = [dict(r) for r in db.execute("SELECT revision,data_source,created_at FROM trip_revisions WHERE trip_id=? ORDER BY revision DESC", (trip_id,))]
            if revision is not None and revision != current_revision:
                snapshot = db.execute("SELECT * FROM trip_revisions WHERE trip_id=? AND revision=?", (trip_id, revision)).fetchone()
                if snapshot is None:
                    raise ValueError("历史配置不存在")
                trip.update(self.trip_row({**trip, "config": snapshot["config"], "revision": snapshot["revision"]}))
                trip["running"] = False
                old_run = db.execute("SELECT * FROM runs WHERE trip_id=? AND revision=? ORDER BY started_at DESC,rowid DESC LIMIT 1", (trip_id, revision)).fetchone()
                trip["latest_run"] = self.run_summary(db, old_run) if old_run else None
                trip["last_run_at"] = old_run["started_at"] if old_run else None
                trip["summary"] = {"historical_count": db.execute("SELECT COUNT(*) FROM best WHERE trip_id=? AND revision=?", (trip_id, revision)).fetchone()[0], "new_low_count": db.execute("SELECT COUNT(*) FROM observations WHERE trip_id=? AND revision=? AND event IS NOT NULL", (trip_id, revision)).fetchone()[0]}
                trip["summary"].update(self.price_summary(db, trip))
                trip["route_validation"] = {"status": "unverified", "revision": revision, "job_id": None, "checked_at": None,
                    "can_enable": False, "results": [], "warnings": [], "errors": [{"code": "HISTORICAL_CONFIGURATION", "message": "历史配置只供查看；航线验证和启用操作仅针对当前配置"}],
                    "progress": {"total": 0, "completed": 0, "current_route": None}, "read_only": True}
            trip["current_revision"] = current_revision
            trip["is_historical"] = trip["revision"] != current_revision
            for job in make_jobs(trip["config"], include_expired=True):
                current = db.execute("SELECT * FROM observations WHERE trip_id=? AND revision=? AND unit_key=? ORDER BY id DESC LIMIT 1", (trip_id, trip["revision"], job["key"])).fetchone()
                historical = db.execute("SELECT * FROM best WHERE trip_id=? AND revision=? AND unit_key=?", (trip_id, trip["revision"], job["key"])).fetchone()
                rows.append({"job": job, "current": self.observation_row(current) if current else None, "candidates": [self.decorate_quote(q) for q in json.loads(current["flights"])] if current else [],
                             "historical": {"price_minor": historical["price_minor"], "quote": self.decorate_quote(json.loads(historical["quote"])), "first_seen_at": historical["first_seen_at"]} if historical else None})
            history = [self.observation_row(r) for r in db.execute("SELECT * FROM observations WHERE trip_id=? AND revision=? ORDER BY id DESC LIMIT 500", (trip_id, trip["revision"]))]
            runs = [self.run_summary(db, r) for r in db.execute("SELECT * FROM runs WHERE trip_id=? AND revision=? ORDER BY started_at DESC,rowid DESC LIMIT 30", (trip_id, trip["revision"]))]
        return {"trip": trip, "prices": rows, "history": history, "runs": runs, "revisions": revisions, "summary": trip["summary"], "route_validation": trip["route_validation"],
                "notifications": self.notifications(trip_id, trip["revision"])}

    def notifications(self, trip_id=None, revision=None, limit=100, offset=0):
        with self.db() as db:
            query = "SELECT n.*,r.revision,rv.data_source FROM notifications n LEFT JOIN runs r ON r.id=n.run_id LEFT JOIN trip_revisions rv ON rv.trip_id=r.trip_id AND rv.revision=r.revision JOIN trips t ON t.id=n.trip_id WHERE t.deleted_at IS NULL"
            args = []
            if trip_id:
                query += " AND n.trip_id=?"
                args.append(trip_id)
            if revision is not None:
                query += " AND r.revision=?"
                args.append(revision)
            result = []
            for row in db.execute(query + " ORDER BY n.created_at DESC,n.rowid DESC LIMIT ? OFFSET ?", [*args, limit, offset]):
                item = dict(row)
                item["payload"] = json.loads(item["payload"])
                item["channel_labels"] = sorted({source_label(e.get("quote", {})) for e in item["payload"].get("events", [])})
                for event in item["payload"].get("events", []):
                    event["quote"] = self.decorate_quote(event.get("quote"))
                result.append(item)
            return result

    def pending_notifications(self):
        with self.db() as db:
            result = []
            for row in db.execute("SELECT * FROM notifications WHERE status IN ('pending','failed') AND (next_attempt_at IS NULL OR next_attempt_at<=?) ORDER BY created_at LIMIT 20", (iso(),)):
                item = dict(row)
                item["payload"] = json.loads(item["payload"])
                result.append(item)
            return result

    @staticmethod
    def page_values(page, page_size, maximum=50):
        try:
            page, page_size = int(page), int(page_size)
        except (TypeError, ValueError):
            raise ValueError("分页参数无效")
        if page < 1 or not 1 <= page_size <= maximum:
            raise ValueError("分页参数超出范围")
        return page, page_size

    @staticmethod
    def date_conditions(date_from=None, date_to=None, column="started_at"):
        from datetime import date, time
        clauses, args = [], []
        try:
            if date_from:
                start = datetime.combine(date.fromisoformat(date_from), time(), ZoneInfo("Asia/Shanghai"))
                clauses.append(column + ">=?")
                args.append(iso(start))
            if date_to:
                end = datetime.combine(date.fromisoformat(date_to) + timedelta(days=1), time(), ZoneInfo("Asia/Shanghai"))
                clauses.append(column + "<?")
                args.append(iso(end))
            if date_from and date_to and date_from > date_to:
                raise ValueError("开始日期不能晚于结束日期")
        except (TypeError, ValueError):
            raise ValueError("历史查询日期无效")
        return clauses, args

    def history_page(self, trip_id, revision=None, page=1, page_size=10, date_from=None, date_to=None):
        trip = self.get_trip(trip_id)
        revision = trip["revision"] if revision is None else int(revision)
        page, page_size = self.page_values(page, page_size)
        dates, args = self.date_conditions(date_from, date_to)
        where = "trip_id=? AND revision=?" + (" AND " + " AND ".join(dates) if dates else "")
        params = [trip_id, revision, *args]
        with self.db() as db:
            total = db.execute("SELECT COUNT(*) FROM runs WHERE " + where, params).fetchone()[0]
            rounds = []
            for run in db.execute("SELECT * FROM runs WHERE " + where + " ORDER BY started_at DESC,rowid DESC LIMIT ? OFFSET ?", [*params, page_size, (page - 1) * page_size]):
                item = self.run_summary(db, run)
                item["observations"] = [self.observation_row(row) for row in db.execute("SELECT * FROM observations WHERE run_id=? ORDER BY id", (run["id"],))]
                rounds.append(item)
        return {"rounds": rounds, "page": page, "page_size": page_size, "total": total, "total_pages": (total + page_size - 1) // page_size}

    def notification_page(self, trip_id, revision=None, scope="current", page=1, page_size=20):
        trip = self.get_trip(trip_id)
        if scope not in ("current", "all"):
            raise ValueError("通知范围无效")
        revision = None if scope == "all" else trip["revision"] if revision is None else int(revision)
        page, page_size = self.page_values(page, page_size)
        with self.db() as db:
            query = "SELECT COUNT(*) FROM notifications n JOIN runs r ON r.id=n.run_id WHERE n.trip_id=?"
            args = [trip_id]
            if revision is not None:
                query += " AND r.revision=?"
                args.append(revision)
            total = db.execute(query, args).fetchone()[0]
        return {"items": self.notifications(trip_id, revision, page_size, (page - 1) * page_size), "scope": scope,
                "page": page, "page_size": page_size, "total": total, "total_pages": (total + page_size - 1) // page_size}

    def price_series(self, trip_id, unit_key, revision=None, date_from=None, date_to=None):
        trip = self.get_trip(trip_id)
        revision = trip["revision"] if revision is None else int(revision)
        dates, args = self.date_conditions(date_from, date_to, "observed_at")
        where = "trip_id=? AND revision=? AND unit_key=?" + (" AND " + " AND ".join(dates) if dates else "")
        with self.db() as db:
            records = db.execute("SELECT status,price_minor,observed_at,quote FROM observations WHERE " + where + " ORDER BY id DESC LIMIT 1001", [trip_id, revision, unit_key, *args]).fetchall()
        points = []
        for row in reversed(records[:1000]):
            quote = json.loads(row["quote"]) if row["quote"] else {}
            points.append({"observed_at": row["observed_at"], "price_minor": row["price_minor"], "status": row["status"],
                           "provider_label": source_label(quote) if quote else None})
        return {"points": points, "has_more": len(records) > 1000}

    def mark_notification(self, notification_id, status, error=""):
        with self.db(True) as db:
            row = db.execute("SELECT attempts,status FROM notifications WHERE id=?", (notification_id,)).fetchone()
            if not row or row["status"] == "submitted":
                return
            attempts = row["attempts"] if row["status"] == "submitting" else row["attempts"] + 1
            next_time = iso(utcnow() + timedelta(seconds=min(3600, 30 * 2 ** min(attempts, 7))))
            db.execute("UPDATE notifications SET status=?,attempts=?,error=?,next_attempt_at=?,submitted_at=? WHERE id=?", (status, attempts, str(error)[:1000], next_time if status != "submitted" else None, iso() if status == "submitted" else None, notification_id))

    def claim_notification(self, notification_id):
        with self.db(True) as db:
            return db.execute("UPDATE notifications SET status='submitting',attempts=attempts+1 WHERE id=? AND status IN ('pending','failed') AND (next_attempt_at IS NULL OR next_attempt_at<=?)", (notification_id, iso())).rowcount == 1
