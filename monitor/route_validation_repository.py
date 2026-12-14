"""Durable verification evidence, independent of observations and price minima."""
import json
import uuid

from .contracts import TripConflict
from .model import canonical, iso
from .route_validation import configuration_hash, existing_quote_results, route_plan


class RouteValidationRepository:
    validation_required = False
    validation_signature = None
    validation_capabilities = None

    def configure_route_validation(self, capabilities, signature):
        self.validation_required = bool(capabilities.get("route_validation_required"))
        self.validation_capabilities = capabilities
        self.validation_signature = signature

    def _validation_busy(self, db, trip_id):
        return bool(db.execute("SELECT 1 FROM route_validations WHERE trip_id=? AND status='running'", (trip_id,)).fetchone())

    def _route_validation(self, db, trip):
        config = trip["config"] if isinstance(trip["config"], dict) else json.loads(trip["config"])
        digest = configuration_hash(config)
        plans = route_plan(config)
        result = {"status": "unverified", "revision": trip["revision"], "job_id": None,
                  "started_at": None, "checked_at": None, "can_enable": False, "results": [], "errors": [], "warnings": [],
                  "progress": {"total": len(plans), "completed": 0, "current_route": None}}
        row = db.execute("SELECT * FROM route_validations WHERE trip_id=? AND revision=? AND config_hash=? ORDER BY started_at DESC,rowid DESC LIMIT 1",
                         (trip["id"], trip["revision"], digest)).fetchone()
        if row and row["source_signature"] == self.validation_signature:
            result.update(json.loads(row["result"]))
            result.update(status=row["status"], revision=row["revision"], job_id=row["id"], started_at=row["started_at"], checked_at=row["finished_at"],
                          can_enable=row["status"] == "passed" and bool(plans), evidence_source="fresh_authenticated_query")
            return result
        if row:
            result["errors"] = [{"code": "SOURCE_CHANGED", "message": "报价服务或主备配置已变更，请重新验证航线"}]
            return result
        if self.validation_capabilities:
            quotes = []
            for record in db.execute("SELECT quote FROM best WHERE trip_id=? AND revision=?", (trip["id"], trip["revision"])):
                try:
                    quotes.append(json.loads(record[0]))
                except (ValueError, TypeError):
                    continue
            for record in db.execute("SELECT flights FROM observations WHERE trip_id=? AND revision=? AND id IN (SELECT MAX(id) FROM observations WHERE trip_id=? AND revision=? GROUP BY unit_key)",
                                     (trip["id"], trip["revision"], trip["id"], trip["revision"])):
                try:
                    quotes.extend(json.loads(record[0]))
                except (ValueError, TypeError):
                    continue
            verified = existing_quote_results(config, quotes, self.validation_capabilities)
            if verified and len(verified) == len(plans):
                result.update(status="passed", can_enable=True, results=verified,
                              checked_at=max(r["checked_at"] for r in verified), evidence_source="existing_verified_quotes",
                              historical_snapshot=True, progress={"total": len(plans), "completed": len(plans), "current_route": None},
                              warnings=[{"code": "HISTORICAL_CAPABILITY_EVIDENCE", "message": "已有当前配置的真实航班报价验证此航线；价格为历史快照，启用后会重新询价"}])
                return result
        if db.execute("SELECT 1 FROM route_validations WHERE trip_id=?", (trip["id"],)).fetchone():
            result["errors"] = [{"code": "CONFIGURATION_CHANGED", "message": "比较条件或报价服务已变更，请重新验证航线"}]
        return result

    def route_validation(self, trip_id):
        with self.db() as db:
            trip = db.execute("SELECT * FROM trips WHERE id=? AND deleted_at IS NULL", (trip_id,)).fetchone()
            if not trip:
                raise ValueError("行程不存在")
            return self._route_validation(db, trip)

    def _assert_route_validated(self, db, trip):
        if not self.validation_required:
            return
        result = self._route_validation(db, trip)
        if not result["can_enable"]:
            raise TripConflict("请先验证航线；验证通过后才能启用监控或立即查询")

    def start_route_validation(self, trip_id):
        job_id, started = str(uuid.uuid4()), iso()
        with self.db(True) as db:
            trip = db.execute("SELECT * FROM trips WHERE id=? AND deleted_at IS NULL", (trip_id,)).fetchone()
            if not trip:
                raise ValueError("行程不存在")
            if self._validation_busy(db, trip_id):
                raise TripConflict("航线正在验证，请等待结果后再操作")
            if trip["status"] == "active":
                raise TripConflict("行程正在监控，请先暂停后再重新验证航线")
            if db.execute("SELECT 1 FROM runs WHERE trip_id=? AND status IN ('running','cancelling')", (trip_id,)).fetchone():
                raise TripConflict("行程正在询价，请等待本轮结束后验证航线")
            config = json.loads(trip["config"])
            plans = route_plan(config)
            payload = {"results": [], "errors": [], "warnings": [], "progress": {"total": len(plans), "completed": 0, "current_route": None}}
            db.execute("INSERT INTO route_validations(id,trip_id,revision,config_hash,source_signature,status,started_at,result) VALUES(?,?,?,?,?,'running',?,?)",
                       (job_id, trip_id, trip["revision"], configuration_hash(config), self.validation_signature, started, canonical(payload)))
        return {"id": job_id, "trip_id": trip_id, "revision": trip["revision"], "config": config,
                "config_hash": configuration_hash(config), "source_signature": self.validation_signature}

    def route_validation_is_active(self, job):
        with self.db() as db:
            row = db.execute("SELECT v.status,t.revision,t.config,t.deleted_at FROM route_validations v JOIN trips t ON t.id=v.trip_id WHERE v.id=?", (job["id"],)).fetchone()
            return bool(row and row["status"] == "running" and not row["deleted_at"] and row["revision"] == job["revision"]
                        and configuration_hash(json.loads(row["config"])) == job["config_hash"])

    def update_route_validation(self, job, results, current_route=None):
        payload = {"results": results, "errors": [], "warnings": [],
                   "progress": {"total": len(route_plan(job["config"])), "completed": len(results), "current_route": current_route}}
        with self.db(True) as db:
            db.execute("UPDATE route_validations SET result=? WHERE id=? AND status='running'", (canonical(payload), job["id"]))

    def finish_route_validation(self, job, results, errors=None, warnings=None):
        errors, warnings = list(errors or []), list(warnings or [])
        expected = len(route_plan(job["config"]))
        passed = bool(expected) and len(results) == expected and all(r["status"] == "passed" for r in results) and not errors
        for row in results:
            if row["status"] != "passed":
                errors.extend({**error, "leg_index": row["leg_index"], "origin": row["origin"], "destination": row["destination"], "date": row["date"]} for error in row["errors"])
            elif row["uncovered_units"]:
                warnings.append({"code": "PARTIAL_TIME_COVERAGE", "leg_index": row["leg_index"], "origin": row["origin"], "destination": row["destination"], "date": row["date"],
                                 "message": f"本次只核验了 {row['matched_quote_count']} 条符合条件的候选；{len(row['uncovered_units'])} 个时段／中转比较单元尚未覆盖，不代表无票"})
            if row["status"] == "passed":
                warnings.extend({"code": "SOURCE_COVERAGE", "leg_index": row["leg_index"], "origin": row["origin"], "destination": row["destination"], "date": row["date"],
                                 "message": str(message)} for message in row.get("warnings", []) if str(message))
        payload = {"results": results, "errors": errors, "warnings": warnings,
                   "progress": {"total": expected, "completed": len(results), "current_route": None}}
        with self.db(True) as db:
            db.execute("UPDATE route_validations SET status=?,finished_at=?,result=? WHERE id=? AND status='running'", ("passed" if passed else "failed", iso(), canonical(payload), job["id"]))
        return self.route_validation(job["trip_id"])

    def recover_route_validations(self):
        with self.db(True) as db:
            for row in db.execute("SELECT * FROM route_validations WHERE status='running'").fetchall():
                result = json.loads(row["result"])
                result["errors"] = [{"code": "INTERRUPTED", "message": "后台在航线验证期间退出，结果未采用；请重新验证"}]
                result["progress"]["current_route"] = None
                db.execute("UPDATE route_validations SET status='failed',finished_at=?,result=? WHERE id=?", (iso(), canonical(result), row["id"]))

    def approved_route_requests(self):
        grants = []
        with self.db() as db:
            for trip in db.execute("SELECT * FROM trips WHERE deleted_at IS NULL"):
                state = self._route_validation(db, trip)
                if state["can_enable"]:
                    grants.extend({"request": row["request"], "unit_keys": row["unit_keys"]} for row in state["results"])
        return grants
