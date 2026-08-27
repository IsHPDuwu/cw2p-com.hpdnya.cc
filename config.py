from ClassWidgets.SDK import ConfigBaseModel
from pydantic import Field


class CentralControlConfig(ConfigBaseModel):
    server_url: str = ""
    device_id: str = ""
    device_token: str = ""
    installation_id: str = ""
    organization_name: str = ""
    group_name: str = ""
    paired: bool = False
    poll_interval_seconds: int = 10
    cursor: int = 0
    schedule_revision: int = 0
    policy_revision: int = 0
    last_sync_time: str = ""
    last_error: str = ""
    owned_locked_keys: list[str] = Field(default_factory=list)
    applied_policy: dict = Field(default_factory=dict)
    policy_original_values: dict = Field(default_factory=dict)
    pending_acknowledgements: list[dict] = Field(default_factory=list)
    completed_command_ids: list[str] = Field(default_factory=list)
    pending_schedule_snapshot: dict = Field(default_factory=dict)
    class_swap_original_config: dict = Field(default_factory=dict)
    class_swap_original_overrides: list[dict] = Field(default_factory=list)
    class_swap_active: bool = False
