"""V0.2 Alpha 通用任务与结局规则的声明式数据模型（无可执行脚本）。"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

RESERVED_EVENT_ID = "$ending"
CONTINUE_BOSS_CHOICE_ID = "$continue_boss"

_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_STATIC_ANCHORS = frozenset({"start", "first_middle", "last_middle", "before_final"})


def _validate_identifier(value: str, field_label: str) -> str:
    if not isinstance(value, str) or not _ID_PATTERN.fullmatch(value):
        raise ValueError(
            f"{field_label} 仅允许 1~64 位字母、数字、下划线或连字符，且不能为空"
        )
    return value


class ScenarioChoice(BaseModel):
    """剧情事件中的互斥选项。"""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., description="选项唯一标识")
    label: str = Field(..., min_length=1, max_length=60, description="选项按钮文案")
    description: str = Field(default="", max_length=240, description="选项补充说明")
    set_flags: list[str] = Field(
        default_factory=list, description="选择该选项后置为 true 的标记列表"
    )

    @field_validator("id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        if value == CONTINUE_BOSS_CHOICE_ID:
            raise ValueError(f"选项 id 不得占用保留标识 {CONTINUE_BOSS_CHOICE_ID}")
        return _validate_identifier(value, "choice.id")


class ScenarioEvent(BaseModel):
    """每个事件每局仅触发与选择一次，选项互斥。"""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., description="事件唯一标识")
    anchor: str = Field(
        ...,
        description="触发锚点：start / first_middle / last_middle / before_final / node:<id>",
    )
    title: str = Field(..., min_length=1, max_length=60, description="事件标题")
    description: str = Field(default="", max_length=600, description="事件正文描述")
    choices: list[ScenarioChoice] = Field(
        ..., min_length=1, description="互斥选项列表（跳过也必须是明确选项）"
    )

    @field_validator("id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        if value == RESERVED_EVENT_ID:
            raise ValueError(f"事件 id 不得占用保留标识 {RESERVED_EVENT_ID}")
        return _validate_identifier(value, "event.id")

    @field_validator("anchor")
    @classmethod
    def _check_anchor(cls, value: str) -> str:
        if value in _STATIC_ANCHORS:
            return value
        if value.startswith("node:") and len(value) > 5:
            node_id = value[5:].strip()
            if node_id:
                return f"node:{node_id}"
        raise ValueError(
            f"不支持的 anchor: {value!r}，可选 start / first_middle / last_middle / before_final / node:<id>"
        )

    @model_validator(mode="after")
    def _check_unique_choices(self) -> "ScenarioEvent":
        seen: set[str] = set()
        for ch in self.choices:
            if ch.id in seen:
                raise ValueError(f"事件 {self.id} 存在重复选项 id: {ch.id}")
            seen.add(ch.id)
        return self


class ScenarioQuest(BaseModel):
    """开局可见的任务进度条目，满足非空 all_of 时完成。"""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., description="任务唯一标识")
    title: str = Field(..., min_length=1, max_length=60, description="任务标题")
    description: str = Field(default="", max_length=240, description="任务描述")
    all_of: list[str] = Field(
        ..., min_length=1, description="完成该任务所需的全部布尔标记（非空）"
    )

    @field_validator("id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        return _validate_identifier(value, "quest.id")


class ScenarioEnding(BaseModel):
    """声明式结局定义。"""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., description="结局唯一标识")
    label: str = Field(..., min_length=1, max_length=60, description="结局按钮/标题文案")
    description: str = Field(default="", max_length=400, description="结局结算描述")
    trigger: Literal["before_final", "boss_cleared"] = Field(
        ...,
        description="before_final 为进入终点战斗前主动选择；boss_cleared 为清敌后自动结局",
    )
    all_of: list[str] = Field(
        default_factory=list,
        description="达成该结局所需的全部布尔标记（为空表示无额外条件）",
    )

    @field_validator("id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        return _validate_identifier(value, "ending.id")


class ScenarioConfig(BaseModel):
    """世界模板可选的通用任务与结局规则（v1）。"""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = Field(
        default=1, description="规则格式版本，首版仅支持 1"
    )
    flags: list[str] = Field(
        default_factory=list, description="局内声明的布尔标记列表（初始均为 false）"
    )
    events: list[ScenarioEvent] = Field(
        default_factory=list, description="声明式剧情事件列表"
    )
    quests: list[ScenarioQuest] = Field(
        default_factory=list, description="任务列表"
    )
    endings: list[ScenarioEnding] = Field(
        ..., min_length=1, description="结局列表（自定义模式至少声明 1 个）"
    )

    @field_validator("flags")
    @classmethod
    def _check_flags(cls, values: list[str]) -> list[str]:
        seen: set[str] = set()
        for f in values:
            _validate_identifier(f, "flags[]")
            if f in seen:
                raise ValueError(f"flags 存在重复标记: {f}")
            seen.add(f)
        return values

    @model_validator(mode="after")
    def _check_integrity(self) -> "ScenarioConfig":
        declared = set(self.flags)

        event_ids: set[str] = set()
        for ev in self.events:
            if ev.id in event_ids:
                raise ValueError(f"events 存在重复事件 id: {ev.id}")
            event_ids.add(ev.id)
            for ch in ev.choices:
                for flag in ch.set_flags:
                    if flag not in declared:
                        raise ValueError(
                            f"events.{ev.id}.choices.{ch.id}.set_flags 引用了未声明标记: {flag}"
                        )

        quest_ids: set[str] = set()
        for q in self.quests:
            if q.id in quest_ids:
                raise ValueError(f"quests 存在重复任务 id: {q.id}")
            quest_ids.add(q.id)
            for flag in q.all_of:
                if flag not in declared:
                    raise ValueError(
                        f"quests.{q.id}.all_of 引用了未声明标记: {flag}"
                    )

        ending_ids: set[str] = set()
        boss_cleared_count = 0
        for end in self.endings:
            if end.id in ending_ids:
                raise ValueError(f"endings 存在重复结局 id: {end.id}")
            ending_ids.add(end.id)
            if end.trigger == "boss_cleared":
                boss_cleared_count += 1
            for flag in end.all_of:
                if flag not in declared:
                    raise ValueError(
                        f"endings.{end.id}.all_of 引用了未声明标记: {flag}"
                    )

        if boss_cleared_count > 1:
            raise ValueError("自动结局（trigger=boss_cleared）最多只能配置一个")

        return self

    @property
    def uses_static_node_anchors(self) -> bool:
        return any(ev.anchor.startswith("node:") for ev in self.events)
