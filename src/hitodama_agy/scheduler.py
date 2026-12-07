"""Background APScheduler runner executing saved Hive Mind routines."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import datetime

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger

from hitodama_agy import pc_actions
from hitodama_agy.hivemind import HiveMindStore, RoutineItem

logger = logging.getLogger(__name__)


class RoutineScheduler:
    """Syncs routines from HiveMindStore into a background APScheduler instance."""

    def __init__(
        self,
        store: HiveMindStore,
        on_prompt_routine: Callable[[str], None] | None = None,
    ) -> None:
        self.store = store
        self.on_prompt_routine = on_prompt_routine
        self._scheduler = BackgroundScheduler()
        self._started = False

    def start(self) -> None:
        """Start the scheduler and load all enabled routines."""
        if not self._started:
            self._scheduler.start()
            self._started = True
        self.reload()

    def stop(self) -> None:
        """Shut down the background scheduler."""
        if self._started:
            self._scheduler.shutdown(wait=False)
            self._started = False

    def reload(self) -> int:
        """Synchronize scheduled jobs with enabled routines in hivemind.db."""
        self._scheduler.remove_all_jobs()
        routines = self.store.list_routines(enabled_only=True)
        count = 0
        for item in routines:
            trigger = self._parse_schedule(item.schedule_spec)
            if trigger is None:
                logger.warning(
                    "Skipping routine %s with invalid schedule %r", item.id, item.schedule_spec
                )
                continue
            self._scheduler.add_job(
                self._run_routine,
                trigger=trigger,
                id=item.id,
                args=[item],
                replace_existing=True,
            )
            count += 1
        return count

    @staticmethod
    def _parse_schedule(spec: str) -> CronTrigger | DateTrigger | None:
        cleaned = spec.strip()
        hm = re.fullmatch(r"(\d{1,2}):(\d{2})", cleaned)
        if hm:
            hour, minute = int(hm.group(1)), int(hm.group(2))
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                return CronTrigger(hour=hour, minute=minute)
            return None

        parts = cleaned.split()
        if len(parts) == 5:
            try:
                return CronTrigger.from_crontab(cleaned)
            except ValueError:
                return None

        try:
            dt = datetime.fromisoformat(cleaned)
            return DateTrigger(run_date=dt)
        except ValueError:
            return None

    def _run_routine(self, item: RoutineItem) -> None:
        try:
            if item.action_type == "app":
                pc_actions.launch_app(item.target)
            elif item.action_type == "search":
                pc_actions.web_search_open(item.target)
            elif item.action_type == "thermal":
                pc_actions.set_thermal_mode(item.target)
            elif item.action_type == "prompt" and self.on_prompt_routine is not None:
                self.on_prompt_routine(item.target)
            self.store.mark_routine_ran(item.id)
        except Exception as exc:
            logger.error("Routine %s failed: %s", item.id, exc)
