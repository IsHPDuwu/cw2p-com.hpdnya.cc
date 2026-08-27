from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import hashlib
import json
from typing import Any
from uuid import uuid4


class ClassSwapController:
    """集控插件内部的临时换课实现，不扩展公共插件 API。"""

    OVERRIDE_PREFIX = "swap_cc_"

    def __init__(self, api: Any, config: Any) -> None:
        self.api = api
        self.config = config

    def export_schedule(self) -> dict[str, Any]:
        schedule = self.api.schedule.get()
        if schedule is None:
            return {}
        return schedule.model_dump(mode="json")

    def schedule_hash(self, schedule: dict[str, Any] | None = None) -> str:
        normalized = deepcopy(schedule if schedule is not None else self.export_schedule())
        normalized["overrides"] = [
            override
            for override in normalized.get("overrides", [])
            if not str(override.get("id", "")).startswith(self.OVERRIDE_PREFIX)
        ]
        encoded = json.dumps(normalized, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def apply(self, payload: dict[str, Any]) -> bool:
        operation = str(payload.get("operation", ""))
        day = int(payload.get("day_of_week", 0))
        week = int(payload.get("week_of_cycle", 0))
        schedule = self.export_schedule()
        self._validate_context(schedule, day, week)
        if not self.config.class_swap_active:
            self.config.class_swap_original_config = self._class_swap_config()
            self.config.class_swap_original_overrides = deepcopy(schedule.get("overrides", []))
            self.config.class_swap_active = True

        if operation == "apply_today":
            records: list[dict[str, Any]] = []
        elif operation == "swap":
            entry_a = str(payload.get("entry_id_a", ""))
            entry_b = str(payload.get("entry_id_b", ""))
            if not entry_a or not entry_b or entry_a == entry_b:
                raise ValueError("需要两个不同的课程 entry ID")
            records = self._swap(schedule, entry_a, entry_b, day, week)
        elif operation == "replace":
            entry_id = str(payload.get("entry_id", ""))
            subject_id = str(payload.get("subject_id", ""))
            if not entry_id or not subject_id:
                raise ValueError("替换课程缺少 entry ID 或 subject ID")
            records = self._replace(schedule, entry_id, subject_id, day, week)
        else:
            raise ValueError(f"不支持的换课操作: {operation}")

        current = self._class_swap_config()
        old_records = current.get("records", []) if current.get("date") == self._today() else []
        self._set_class_swap(day, week, [*old_records, *records])
        return self._update_schedule(schedule)

    def restore(self) -> bool:
        schedule = self.export_schedule()
        if not schedule:
            self._set_class_swap_data(self.config.class_swap_original_config)
            self.config.class_swap_original_config = {}
            self.config.class_swap_original_overrides = []
            self.config.class_swap_active = False
            self.api.config.save()
            return True
        schedule["overrides"] = deepcopy(self.config.class_swap_original_overrides)
        self._set_class_swap_data(self.config.class_swap_original_config)
        self.config.class_swap_original_config = {}
        self.config.class_swap_original_overrides = []
        self.config.class_swap_active = False
        self.api.config.save()
        return self._update_schedule(schedule)

    def _swap(
        self, schedule: dict[str, Any], entry_a: str, entry_b: str, day: int, week: int
    ) -> list[dict[str, Any]]:
        effective_a = self._effective_entry(schedule, entry_a, day, week)
        effective_b = self._effective_entry(schedule, entry_b, day, week)
        self._set_override(schedule, entry_a, day, week, effective_b)
        self._set_override(schedule, entry_b, day, week, effective_a)
        return [
            {
                "type": "swap",
                "entry_a": entry_a,
                "entry_b": entry_b,
                "old_subject": effective_a.get("subjectId", ""),
                "new_subject": effective_b.get("subjectId", ""),
                "timestamp": datetime.now().isoformat(),
            }
        ]

    def _replace(
        self, schedule: dict[str, Any], entry_id: str, subject_id: str, day: int, week: int
    ) -> list[dict[str, Any]]:
        subject_ids = {str(subject.get("id", "")) for subject in schedule.get("subjects", [])}
        if subject_id not in subject_ids:
            raise ValueError(f"课表中不存在科目: {subject_id}")
        old = self._effective_entry(schedule, entry_id, day, week)
        self._set_override(
            schedule,
            entry_id,
            day,
            week,
            {"subjectId": subject_id, "title": ""},
        )
        return [
            {
                "type": "replace",
                "entry_a": entry_id,
                "entry_b": "",
                "old_subject": old.get("subjectId", ""),
                "new_subject": subject_id,
                "timestamp": datetime.now().isoformat(),
            }
        ]

    def _effective_entry(
        self, schedule: dict[str, Any], entry_id: str, day: int, week: int
    ) -> dict[str, Any]:
        entry = next(
            (
                item
                for timeline in schedule.get("days", [])
                for item in timeline.get("entries", [])
                if item.get("id") == entry_id
            ),
            None,
        )
        if entry is None:
            raise ValueError(f"课表中不存在课程: {entry_id}")
        result = deepcopy(entry)
        max_cycle = int(schedule.get("meta", {}).get("maxWeekCycle", 1) or 1)
        best_priority = -1
        for override in schedule.get("overrides", []):
            if override.get("entryId") != entry_id:
                continue
            days = override.get("dayOfWeek")
            if days and day not in days:
                continue
            priority = self._week_priority(override.get("weeks"), week, max_cycle)
            if priority <= best_priority:
                continue
            best_priority = priority
            for key in ("subjectId", "title", "startTime", "endTime"):
                if override.get(key):
                    result[key] = override[key]
        return result

    def _set_override(
        self,
        schedule: dict[str, Any],
        entry_id: str,
        day: int,
        week: int,
        values: dict[str, Any],
    ) -> None:
        max_cycle = int(schedule.get("meta", {}).get("maxWeekCycle", 1) or 1)
        weeks: str | int = week if max_cycle > 1 else "all"
        overrides = schedule.setdefault("overrides", [])
        overrides[:] = [
            item
            for item in overrides
            if not (
                str(item.get("id", "")).startswith(self.OVERRIDE_PREFIX)
                and item.get("entryId") == entry_id
                and item.get("dayOfWeek") == [day]
                and item.get("weeks") == weeks
            )
        ]
        overrides.append(
            {
                "id": f"{self.OVERRIDE_PREFIX}{uuid4().hex}",
                "entryId": entry_id,
                "dayOfWeek": [day],
                "weeks": weeks,
                "subjectId": values.get("subjectId") or None,
                "title": values.get("title") or None,
                "startTime": values.get("startTime") or None,
                "endTime": values.get("endTime") or None,
            }
        )

    def _validate_context(self, schedule: dict[str, Any], day: int, week: int) -> None:
        if not schedule:
            raise RuntimeError("客户端当前没有可用课表")
        if day < 1 or day > 7:
            raise ValueError("星期必须在 1 到 7 之间")
        max_cycle = int(schedule.get("meta", {}).get("maxWeekCycle", 1) or 1)
        if week < 1 or week > max_cycle:
            raise ValueError(f"周期周必须在 1 到 {max_cycle} 之间")
        if not any(
            day in (timeline.get("dayOfWeek") or [])
            and self._week_priority(timeline.get("weeks"), week, max_cycle) >= 0
            for timeline in schedule.get("days", [])
        ):
            raise ValueError("课表中不存在指定星期和周期周")

    @staticmethod
    def _week_priority(selector: Any, week: int, max_cycle: int) -> int:
        if isinstance(selector, list) and week in selector:
            return 3
        if isinstance(selector, int) and week >= selector and (week - selector) % max_cycle == 0:
            return 2
        if selector in ("all", None):
            return 1
        return -1

    def _update_schedule(self, schedule: dict[str, Any]) -> bool:
        readonly = self.api.schedule.readonly
        self.api.schedule.set_readonly(False)
        try:
            return bool(self.api.schedule.update(schedule))
        finally:
            self.api.schedule.set_readonly(readonly)

    def _set_class_swap(self, day: int, week: int, records: list[dict[str, Any]]) -> None:
        self._set_class_swap_data(
            {
                "date": self._today(),
                "day_of_week": day,
                "week_of_cycle": week,
                "records": records,
            }
        )

    def _class_swap_config(self) -> dict[str, Any]:
        value = self.api.globalconfig.configs.data.get("schedule", {}).get("class_swap", {})
        return deepcopy(value) if isinstance(value, dict) else {}

    def _set_class_swap_data(self, value: dict[str, Any]) -> None:
        configs = self.api.globalconfig.configs
        configs.set("schedule.class_swap", value)
        configs.save()

    @staticmethod
    def _today() -> str:
        return datetime.now().strftime("%Y-%m-%d")
