"""Hourly scheduler, bounded parallel searches, and persisted notifications."""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from .model import iso, make_jobs, utcnow
from .notifier import NotificationUnconfirmed
from .contracts import TripConflict
from .route_validation import configuration_hash, precheck, route_plan

LOG = logging.getLogger("flight-monitor")


class Engine:
    def __init__(self, store, provider, notifier):
        self.store, self.provider, self.notifier = store, provider, notifier
        self.trip_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="trip")
        self.stop_event = threading.Event()
        self.notify_lock = threading.Lock()
        self.thread = None
        self.validation_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="route-verification")
        if hasattr(provider, "capabilities_data") and hasattr(store, "configure_route_validation"):
            store.configure_route_validation(provider.capabilities_data, provider.validation_signature)
            self.refresh_route_authorizations()

    def start(self):
        self.store.recover_interrupted()
        self.thread = threading.Thread(target=self.loop, daemon=True, name="scheduler")
        self.thread.start()

    def close(self):
        self.stop_event.set()
        self.trip_pool.shutdown(wait=False, cancel_futures=True)
        self.validation_pool.shutdown(wait=False, cancel_futures=True)

    def refresh_route_authorizations(self):
        if hasattr(self.provider, "set_route_authorizations") and hasattr(self.store, "approved_route_requests"):
            self.provider.set_route_authorizations(self.store.approved_route_requests())

    def assert_route_validated(self, config, trip_id=None):
        if not getattr(self.provider, "validation_required", False):
            return
        if not trip_id:
            raise TripConflict("请先保存行程并验证航线；验证通过后才能启用监控")
        trip = self.store.get_trip(trip_id)
        if configuration_hash(config) != configuration_hash(trip["config"]):
            raise TripConflict("比较条件已改变，请先保存并重新验证航线")
        if not trip["route_validation"]["can_enable"]:
            raise TripConflict("请先验证航线；验证通过后才能启用监控或立即查询")
        self.refresh_route_authorizations()

    def launch_route_validation(self, trip_id):
        if not hasattr(self.provider, "verify_route"):
            raise ValueError("当前报价服务尚未提供航线验证入口")
        job = self.store.start_route_validation(trip_id)
        self.validation_pool.submit(self.verify_routes, job)
        return self.store.route_validation(trip_id)

    def verify_routes(self, job):
        results, errors, warnings = [], [], []
        try:
            errors = precheck(job["config"], self.provider.capabilities_data)
            if not errors:
                for plan in route_plan(job["config"]):
                    cancelled = lambda: self.stop_event.is_set() or not self.store.route_validation_is_active(job)
                    if cancelled():
                        errors.append({"code": "INTERRUPTED", "message": "航线验证已中断，请重新验证"})
                        break
                    self.store.update_route_validation(job, results, plan["request"])
                    result = self.provider.verify_route(plan, cancelled)
                    if result is None:
                        errors.append({"code": "INTERRUPTED", "message": "航线验证已中断，请重新验证"})
                        break
                    results.append(result)
                    self.store.update_route_validation(job, results)
        except Exception:
            LOG.exception("route verification failed")
            errors.append({"code": "VERIFICATION_ERROR", "message": "验证处理异常，未采用报价；请稍后重试或查看运行日志"})
        finally:
            self.store.finish_route_validation(job, results, errors, warnings)
            self.refresh_route_authorizations()

    def launch(self, trip_id, manual=False):
        trip = self.store.get_trip(trip_id)
        self.assert_route_validated(trip["config"], trip_id)
        if not manual and trip["status"] != "active":
            raise ValueError("行程未启动")
        if manual and trip["status"] in ("stopped", "completed"):
            raise ValueError("行程已结束，请先重新启动")
        jobs = make_jobs(trip["config"])
        if not jobs:
            self.store.change_status(trip_id, "completed")
            raise ValueError("所有出行日期或时间段均已结束")
        check = self.preflight(trip["config"])
        if not check["valid"]:
            raise ValueError("；".join(item["message"] for item in check["errors"]))
        if hasattr(self.provider, "ensure_available"):
            self.provider.ensure_available()
        run = self.store.start_run(trip_id, len(jobs))
        self.trip_pool.submit(self.run, run, jobs)
        return run["id"]

    def validate_config(self, config):
        if hasattr(self.provider, "validate_config"):
            self.provider.validate_config(config)

    def preflight(self, config):
        self.validate_config(config)
        self.refresh_route_authorizations()
        result = self.provider.preflight(config) if hasattr(self.provider, "preflight") else {"valid": True, "errors": [], "warnings": []}
        if not make_jobs(config):
            result = {**result, "valid": False, "errors": [*result["errors"], {"code": "EXPIRED", "message": "所有出发日期或时段均已结束"}]}
        return result

    def ensure_available(self):
        if hasattr(self.provider, "ensure_available"):
            self.provider.ensure_available()

    def run(self, run, jobs):
        error = None
        LOG.info("run_started trip=%s run=%s jobs=%d", run["trip_id"], run["id"], len(jobs))
        try:
            def search(job):
                if self.stop_event.is_set() or not self.store.run_is_active(run["id"]):
                    return job, None
                result = self.provider.search(job, cancelled=lambda: self.stop_event.is_set() or not self.store.run_is_active(run["id"]))
                return job, result
            grouped = hasattr(self.provider, "group_jobs") and hasattr(self.provider, "search_group")
            queries = self.provider.group_jobs(jobs) if grouped else jobs
            def search_query(query):
                if grouped:
                    if self.stop_event.is_set() or not self.store.run_is_active(run["id"]):
                        return []
                    return self.provider.search_group(query, cancelled=lambda: self.stop_event.is_set() or not self.store.run_is_active(run["id"]))
                return [search(query)]
            with ThreadPoolExecutor(max_workers=2, thread_name_prefix="query") as pool:
                futures = [pool.submit(search_query, query) for query in queries]
                for future in as_completed(futures):
                    if self.stop_event.is_set() or not self.store.run_is_active(run["id"]):
                        for pending in futures:
                            pending.cancel()
                        break
                    try:
                        results = future.result()
                    except Exception:
                        LOG.exception("query worker failed")
                        error = "查询处理出现错误，请查看运行日志"
                        continue
                    for job, result in results:
                        if result is not None:
                            self.store.record_observation(run["id"], job, result)
        except Exception:
            LOG.exception("run failed")
            error = "本轮查询异常中断，请查看运行日志"
        finally:
            self.store.finish_run(run["id"], error)
            self.flush_notifications()
            LOG.info("run_finished trip=%s run=%s", run["trip_id"], run["id"])

    def flush_notifications(self):
        if not self.notify_lock.acquire(blocking=False):
            return
        try:
            for item in self.store.pending_notifications():
                if not self.store.claim_notification(item["id"]):
                    continue
                try:
                    status = self.notifier.send(item["payload"])
                    self.store.mark_notification(item["id"], status)
                except NotificationUnconfirmed as error:
                    self.store.mark_notification(item["id"], "unconfirmed", str(error))
                except Exception as error:
                    self.store.mark_notification(item["id"], "failed", str(error))
                    LOG.warning("notification_failed id=%s", item["id"])
        finally:
            self.notify_lock.release()

    def loop(self):
        while not self.stop_event.is_set():
            try:
                for trip_id in self.store.due_trips():
                    try:
                        self.launch(trip_id)
                    except ValueError as error:
                        if hasattr(self.store, "set_trip_error"):
                            self.store.set_trip_error(trip_id, str(error))
                self.flush_notifications()
            except Exception:
                LOG.exception("scheduler tick failed")
            self.stop_event.wait(5)
