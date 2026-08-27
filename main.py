from __future__ import annotations

import socket
from datetime import datetime, timezone
from uuid import uuid4

from loguru import logger
from PySide6.QtCore import QTimer, Signal, Slot

from ClassWidgets.SDK import CW2Plugin, NotificationLevel, PluginAPI

from class_swap import ClassSwapController
from config import CentralControlConfig
from worker import NetworkWorker

PLUGIN_VERSION = "0.1.0"


class Plugin(CW2Plugin):
    configChanged = Signal()
    syncStatusChanged = Signal(str, str)
    pairResult = Signal(bool, str)

    def __init__(self, api: PluginAPI) -> None:
        super().__init__(api)
        self._config = CentralControlConfig()
        self._worker = NetworkWorker(self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.doSync)
        self._syncing = False
        self._sent_acknowledgements: list[dict] = []
        self._sent_schedule_snapshot: dict = {}
        self._notification_provider = None
        self._class_swap = ClassSwapController(api, self._config)

        self._worker.pairFinished.connect(self._on_pair_finished)
        self._worker.syncFinished.connect(self._on_sync_finished)
        self._worker.unpairFinished.connect(self._on_unpair_finished)
        self._worker.diagnosticsFinished.connect(self._on_diagnostics_finished)

    def on_load(self) -> None:
        super().on_load()
        self.api.config.register_plugin_model(self.pid, self._config)
        if not self._config.installation_id:
            self._config.installation_id = str(uuid4())
            self.api.config.save()
        self.api.ui.register_settings_page(
            qml_path="qml/CentralControlSettings.qml",
            title="集控",
            icon="ic_fluent_cloud_sync_20_regular",
        )
        self._notification_provider = self.api.notification.register_provider(
            "com.hpdnya.cc.broadcast",
            name="集控广播",
            icon="ic_fluent_megaphone_20_regular",
            use_system_notify=True,
        )
        if self._config.applied_policy:
            self._reapply_policy()
        if self._config.paired:
            if self._config.device_token:
                self._schedule_next_sync(1)
            else:
                self._set_error("设备凭据缺失，请解除绑定后重新配对")
        logger.info("[CentralControl] com.hpdnya.cc loaded")

    def on_unload(self) -> None:
        self._timer.stop()
        self._worker.shutdown()
        self._restore_policy(clear=False)
        logger.info("[CentralControl] unloaded")

    @Slot(result=str)
    def getServerUrl(self) -> str:
        return self._config.server_url

    @Slot(result=bool)
    def isPaired(self) -> bool:
        return self._config.paired

    @Slot(result=str)
    def getOrganizationName(self) -> str:
        return self._config.organization_name

    @Slot(result=str)
    def getGroupName(self) -> str:
        return self._config.group_name

    @Slot(result=str)
    def getLastSyncTime(self) -> str:
        return self._config.last_sync_time

    @Slot(result=str)
    def getLastError(self) -> str:
        return self._config.last_error

    @Slot(str, str, str)
    def doPair(self, server_url: str, pairing_code: str, device_name: str) -> None:
        if self._syncing or self._config.paired:
            return
        server_url = server_url.strip().rstrip("/")
        if not server_url or not pairing_code.strip():
            self.pairResult.emit(False, "服务器地址和配对码不能为空")
            return
        self._syncing = True
        self.syncStatusChanged.emit("syncing", "正在配对...")
        self._worker.pair(
            server_url,
            {
                "protocol_version": 1,
                "pairing_code": pairing_code.strip().upper(),
                "installation_id": self._config.installation_id,
                "device_name": device_name.strip() or socket.gethostname(),
                "app_version": self._application_info().get("version", ""),
                "plugin_version": PLUGIN_VERSION,
                "platform": self._worker.platform_name(),
                "capabilities": [
                    "schedule", "policy", "notification", "command_ack", "actions",
                    "schedule_snapshot", "class_swap",
                ],
            },
        )
        self._pending_server_url = server_url

    @Slot()
    def doUnpair(self) -> None:
        if not self._config.paired or self._syncing:
            return
        token = self._config.device_token
        if not token:
            self._set_error("设备凭据缺失")
            return
        self._syncing = True
        self.syncStatusChanged.emit("syncing", "正在解除绑定...")
        self._worker.unpair(self._config.server_url, token)

    @Slot()
    def doSync(self) -> None:
        if not self._config.paired or self._syncing:
            return
        token = self._config.device_token
        if not token:
            self._set_error("设备凭据缺失")
            return
        self._syncing = True
        self.syncStatusChanged.emit("syncing", "正在同步...")
        self._sent_acknowledgements = [
            dict(item) for item in self._config.pending_acknowledgements
        ]
        self._sent_schedule_snapshot = dict(self._config.pending_schedule_snapshot)
        remaining = self.api.runtime.remaining_time
        runtime_title = self.api.runtime.current_title or ""
        if not runtime_title and self.api.runtime.current_subject:
            runtime_title = self.api.runtime.current_subject.get("name", "")
        self._worker.sync(
            self._config.server_url,
            token,
            {
                "protocol_version": 1,
                "cursor": self._config.cursor,
                "schedule_revision": self._config.schedule_revision,
                "policy_revision": self._config.policy_revision,
                "app_version": self._application_info().get("version", ""),
                "plugin_version": PLUGIN_VERSION,
                "platform": self._worker.platform_name(),
                "runtime": {
                    "status": self.api.runtime.current_status,
                    "title": runtime_title,
                    "remaining_seconds": remaining["minute"] * 60 + remaining["second"],
                },
                "acknowledgements": self._sent_acknowledgements,
                "last_error": self._config.last_error,
                "schedule_snapshot": self._sent_schedule_snapshot or None,
            },
        )

    @Slot(bool, dict, str)
    def _on_pair_finished(self, success: bool, data: dict, error: str) -> None:
        self._syncing = False
        if not success:
            self._set_error(error)
            self.pairResult.emit(False, error)
            return
        try:
            device_id = data["device_id"]
            self._config.server_url = self._pending_server_url
            self._config.device_id = device_id
            self._config.device_token = data["device_token"]
            self._config.organization_name = data["organization_name"]
            self._config.group_name = data["group_name"]
            self._config.poll_interval_seconds = data.get("poll_interval_seconds", 10)
            self._config.paired = True
            self._config.last_error = ""
            self.api.config.save()
        except Exception as exc:
            self._set_error(f"无法保存配对信息: {exc}")
            self.pairResult.emit(False, self._config.last_error)
            return
        self.configChanged.emit()
        self.pairResult.emit(True, "配对成功")
        self.syncStatusChanged.emit("success", "配对成功")
        self._schedule_next_sync(1)

    @Slot(bool, dict, str)
    def _on_sync_finished(self, success: bool, data: dict, error: str) -> None:
        self._syncing = False
        if not success:
            self._set_error(error)
            self._schedule_next_sync(min(self._config.poll_interval_seconds * 3, 60))
            return
        try:
            if schedule := data.get("schedule"):
                managed_name = "_management"
                managed_exists = any(
                    item.get("name") == managed_name
                    for item in self.api.schedulemanagement.list()
                )
                prepared = (
                    self.api.schedulemanagement.switch(managed_name)
                    if managed_exists
                    else self.api.schedulemanagement.add(managed_name)
                )
                if prepared and not managed_exists:
                    prepared = self.api.schedulemanagement.switch(managed_name)
                readonly = self.api.schedule.readonly
                self.api.schedule.set_readonly(False)
                try:
                    updated = prepared and self.api.schedule.update(schedule["data"])
                    saved = updated and self.api.schedulemanagement.save(managed_name)
                finally:
                    self.api.schedule.set_readonly(readonly)
                if not saved:
                    raise RuntimeError("课表验证或保存失败")
                self._config.schedule_revision = schedule["revision"]
            if policy := data.get("policy"):
                self._apply_policy(policy["data"])
                self._config.policy_revision = policy["revision"]
            self._config.organization_name = data.get(
                "organization_name", self._config.organization_name
            )
            self._config.group_name = data.get("group_name", self._config.group_name)
            acknowledgements = []
            restart_requested = False
            completed_ids = list(self._config.completed_command_ids)
            completed_id_set = set(completed_ids)
            for command in data.get("commands", []):
                command_id = command.get("command_id", "")
                logger.info(
                    f"[CentralControl] executing command {command_id}: {command.get('type')}"
                )
                if command_id in completed_id_set:
                    acknowledgements.append({"command_id": command_id, "status": "succeeded"})
                    continue
                acknowledgement, should_restart = self._execute_command(command)
                acknowledgements.append(acknowledgement)
                if acknowledgement["status"] == "succeeded":
                    completed_ids.append(command_id)
                    completed_id_set.add(command_id)
                    logger.info(f"[CentralControl] command {command_id} succeeded")
                elif acknowledgement["status"] == "failed":
                    logger.error(
                        f"[CentralControl] command {command_id} failed: "
                        f"{acknowledgement.get('message', '')}"
                    )
                restart_requested = restart_requested or should_restart
            pending_during_sync = [
                item
                for item in self._config.pending_acknowledgements
                if item not in self._sent_acknowledgements
            ]
            merged_acknowledgements = {
                item.get("command_id", ""): item for item in acknowledgements
            }
            for item in pending_during_sync:
                merged_acknowledgements[item.get("command_id", "")] = item
            self._config.pending_acknowledgements = [
                item for command_id, item in merged_acknowledgements.items() if command_id
            ]
            self._config.completed_command_ids = completed_ids[-500:]
            if (
                self._sent_schedule_snapshot
                and self._config.pending_schedule_snapshot == self._sent_schedule_snapshot
            ):
                self._config.pending_schedule_snapshot = {}
            self._config.cursor = data.get("cursor", self._config.cursor)
            self._config.poll_interval_seconds = data.get("poll_interval_seconds", 10)
            self._config.last_sync_time = datetime.now(timezone.utc).isoformat()
            self._config.last_error = ""
            self.api.config.save()
            self.configChanged.emit()
            command_count = len(data.get("commands", []))
            sync_message = (
                f"同步成功，已处理 {command_count} 条指令"
                if command_count
                else "同步成功"
            )
            self.syncStatusChanged.emit("success", sync_message)
            if restart_requested:
                QTimer.singleShot(0, self.api.application.restart)
                return
        except Exception as exc:
            logger.exception("[CentralControl] failed to apply sync response")
            self._set_error(str(exc))
        self._schedule_next_sync(1 if self._config.pending_acknowledgements else self._config.poll_interval_seconds)

    @Slot(bool, str)
    def _on_unpair_finished(self, success: bool, error: str) -> None:
        self._syncing = False
        if not success:
            self._set_error(error)
            return
        self._restore_policy(clear=True)
        defaults = CentralControlConfig(installation_id=self._config.installation_id)
        for field_name in type(self._config).model_fields:
            setattr(self._config, field_name, getattr(defaults, field_name))
        self.api.config.save()
        self.configChanged.emit()
        self.syncStatusChanged.emit("success", "已解除绑定")

    @Slot(str, bool, str)
    def _on_diagnostics_finished(self, command_id: str, success: bool, error: str) -> None:
        acknowledgement = {
            "command_id": command_id,
            "status": "succeeded" if success else "failed",
        }
        if not success:
            acknowledgement.update(
                error_code="diagnostics_upload_failed",
                message=error[:500],
            )
            self._config.last_error = f"诊断上传失败: {error}"[:1000]
        else:
            self._config.last_error = ""
            if command_id not in self._config.completed_command_ids:
                self._config.completed_command_ids = [
                    *self._config.completed_command_ids,
                    command_id,
                ][-500:]
        pending = [
            item
            for item in self._config.pending_acknowledgements
            if item.get("command_id") != command_id
        ]
        pending.append(acknowledgement)
        self._config.pending_acknowledgements = pending
        self.api.config.save()
        self._schedule_next_sync(1)

    def _apply_policy(self, policy: dict) -> None:
        keys = set(policy.get("locked_keys", []))
        overrides = policy.get("overrides", {})
        invalid = [key for key in keys | set(overrides) if not self._config_key_exists(key)]
        if invalid:
            raise ValueError(f"策略包含不存在的配置项: {', '.join(sorted(invalid))}")
        self._restore_policy(clear=True)
        configs = self.api.globalconfig.configs
        self._config.policy_original_values = {
            key: self._get_config_value(key) for key in overrides
        }
        for key, value in overrides.items():
            configs.set(key, value)
        self.api.globalconfig.lock(keys)
        self.api.schedule.set_readonly(bool(policy.get("schedule_readonly", True)))
        self._config.owned_locked_keys = sorted(keys)
        self._config.applied_policy = policy

    def _reapply_policy(self) -> None:
        policy = self._config.applied_policy
        overrides = policy.get("overrides", {})
        keys = set(policy.get("locked_keys", []))
        configs = self.api.globalconfig.configs
        for key, value in overrides.items():
            configs.set(key, value)
        self.api.globalconfig.lock(keys)
        self.api.schedule.set_readonly(bool(policy.get("schedule_readonly", True)))
        self._config.owned_locked_keys = sorted(keys)

    def _restore_policy(self, *, clear: bool) -> None:
        if self._config.owned_locked_keys:
            self.api.globalconfig.unlock(set(self._config.owned_locked_keys))
        configs = self.api.globalconfig.configs
        for key, value in self._config.policy_original_values.items():
            configs.set(key, value)
        self.api.schedule.set_readonly(False)
        if clear:
            self._config.owned_locked_keys = []
            self._config.applied_policy = {}
            self._config.policy_original_values = {}

    def _get_config_value(self, key: str):
        value = self.api.globalconfig.configs.data
        for part in key.split("."):
            value = value[part]
        return value

    def _config_key_exists(self, key: str) -> bool:
        try:
            self._get_config_value(key)
            return True
        except (KeyError, TypeError):
            return False

    def _execute_command(self, command: dict) -> tuple[dict, bool]:
        command_id = command.get("command_id", "")
        try:
            command_type = command.get("type")
            logger.debug(f"[CentralControl] command payload: {command_type} ({command_id})")
            if command_type == "refresh_status":
                logger.info("[CentralControl] runtime status refreshed")
            elif command_type == "restart_app":
                return {"command_id": command_id, "status": "succeeded"}, True
            elif command_type == "upload_diagnostics":
                token = self._config.device_token
                if not token:
                    raise RuntimeError("设备凭据缺失")
                self._worker.upload_diagnostics(
                    command_id,
                    self._config.server_url,
                    token,
                    {
                        "app_version": self._application_info().get("version", ""),
                        "plugin_version": PLUGIN_VERSION,
                        "last_error": self._config.last_error,
                        "logs": self.api.diagnostics.get_logs(200),
                    },
                )
                return {"command_id": command_id, "status": "accepted"}, False
            elif command_type == "show_notification":
                payload = command.get("payload", {})
                self._notification_provider.push(
                    level=int(payload.get("level", NotificationLevel.INFO)),
                    title=str(payload.get("title", "集控通知")),
                    message=str(payload.get("message", "")),
                    duration=int(payload.get("duration", 8000)),
                    closable=bool(payload.get("closable", True)),
                )
            elif command_type == "trigger_action":
                payload = command.get("payload", {})
                action_id = str(payload.get("action_id", "")).strip()
                if not action_id:
                    raise ValueError("Action ID 不能为空")
                self.api.actions.get(action_id).emit()
                logger.info(f"[CentralControl] triggered action: {action_id}")
            elif command_type == "request_schedule_snapshot":
                payload = command.get("payload", {})
                request_id = str(payload.get("request_id", "")).strip()
                if not request_id:
                    raise ValueError("课表上传请求 ID 为空")
                schedule = self._class_swap.export_schedule()
                if not schedule:
                    raise RuntimeError("客户端当前没有可上传的课表")
                self._config.pending_schedule_snapshot = {
                    "request_id": request_id,
                    "schedule": schedule,
                }
            elif command_type == "apply_class_swap":
                payload = command.get("payload", {})
                schedule = self._class_swap.export_schedule()
                expected_hash = str(payload.get("schedule_hash", ""))
                if expected_hash and self._class_swap.schedule_hash(schedule) != expected_hash:
                    raise RuntimeError("客户端课表在上传后已发生变化，请重新获取课表")
                applied = self._class_swap.apply(payload)
                if not applied:
                    raise RuntimeError("客户端未能应用临时换课")
            elif command_type == "restore_class_swap":
                if not self._class_swap.restore():
                    raise RuntimeError("客户端未能恢复临时换课")
            else:
                raise ValueError(f"不支持的命令: {command_type}")
            return {"command_id": command_id, "status": "succeeded"}, False
        except Exception as exc:
            return (
                {
                    "command_id": command_id,
                    "status": "failed",
                    "error_code": "command_failed",
                    "message": str(exc)[:500],
                },
                False,
            )

    def _application_info(self) -> dict:
        try:
            return self.api.application.get_info()
        except AttributeError:
            return {}

    def _schedule_next_sync(self, seconds: int) -> None:
        if self._config.paired:
            self._timer.start(max(1, seconds) * 1000)

    def _set_error(self, message: str) -> None:
        self._config.last_error = message[:1000]
        self.api.config.save()
        self.configChanged.emit()
        self.syncStatusChanged.emit("error", message)
