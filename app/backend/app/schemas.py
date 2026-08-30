"""Request and response contracts for the MVP API."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ActivityType(StrEnum):
    CONVERSATION = "conversation"
    CORRECTION = "correction"
    ROLE_PLAY = "role_play"
    QUESTION_REVIEW = "question_review"
    PLANNING = "planning"


class LearningReason(StrEnum):
    COURSE_FOLLOW_UP = "course_follow_up"
    ERROR_REVIEW = "error_review"
    FREE_PRACTICE = "free_practice"
    PLAN_EXECUTION = "plan_execution"
    OTHER = "other"


class ContentSource(StrEnum):
    DUOLINGO = "duolingo"
    SPEAK = "speak"
    WALL_STREET_ENGLISH = "wall_street_english"
    FREE_TALK = "free_talk"
    OTHER = "other"


class Speaker(StrEnum):
    USER = "user"
    COACH = "coach"


class PlanType(StrEnum):
    NEXT_SESSION = "next_session"
    DAILY = "daily"


class PlanStatus(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"
    SUPERSEDED = "superseded"


class PlanItemType(StrEnum):
    REVIEW = "review"
    QUESTION_REVIEW = "question_review"
    CONVERSATION = "conversation"


class PlanItemStatus(StrEnum):
    PENDING = "pending"
    DONE = "done"
    SKIPPED = "skipped"


class LLMAnalysisMode(StrEnum):
    INCREMENTAL = "incremental"
    CUMULATIVE = "cumulative"


class SessionCreate(BaseModel):
    user_id: UUID
    activity_type: ActivityType
    learning_reason: LearningReason
    content_source: ContentSource
    topic: str | None = Field(default=None, max_length=500)


class SessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    activity_type: ActivityType
    learning_reason: LearningReason
    content_source: ContentSource
    topic: str | None
    started_at: datetime
    ended_at: datetime | None


class UtteranceCreate(BaseModel):
    client_event_id: UUID
    speaker: Speaker
    transcript: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class UtteranceResponse(BaseModel):
    id: UUID
    session_id: UUID
    client_event_id: UUID
    speaker: Speaker
    transcript: str
    sequence_no: int
    metadata: dict[str, Any]
    analysis_job_id: UUID | None
    created: bool


class SessionCompleteResponse(BaseModel):
    session_id: UUID
    ended_at: datetime
    session_plan_job_id: UUID
    created: bool


class LearningPlanCreate(BaseModel):
    user_id: UUID
    plan_type: PlanType = PlanType.NEXT_SESSION
    scheduled_for: date = Field(default_factory=date.today)


class LearningPlanItemResponse(BaseModel):
    id: UUID
    position: int
    item_type: PlanItemType
    title: str
    instruction: str
    pattern_id: UUID | None
    source: str | None
    estimated_minutes: int
    status: PlanItemStatus


class LearningPlanResponse(BaseModel):
    id: UUID
    user_id: UUID
    plan_type: PlanType
    scheduled_for: date
    status: PlanStatus
    rationale: dict[str, Any]
    items: list[LearningPlanItemResponse]
    created: bool = False


class PlanItemStatusUpdate(BaseModel):
    status: PlanItemStatus


class LearningContextSession(BaseModel):
    activity_type: ActivityType
    content_source: ContentSource
    topic: str | None
    started_at: datetime


class LearningContextReviewTask(BaseModel):
    id: UUID
    task_type: str
    target_form: str
    scenario_context: str
    due_at: datetime


class LearningContextErrorPattern(BaseModel):
    id: UUID
    category: str
    target_form: str
    frequency: int
    mastery_score: float
    next_review_at: datetime | None


class LearningContextResponse(BaseModel):
    user_id: UUID
    recent_sessions: list[LearningContextSession]
    pending_review_tasks: list[LearningContextReviewTask]
    top_error_patterns: list[LearningContextErrorPattern]


class LLMAnalysisCreate(BaseModel):
    user_id: UUID
    analysis_mode: LLMAnalysisMode = LLMAnalysisMode.INCREMENTAL


class LLMAnalysisRunResponse(BaseModel):
    id: UUID
    user_id: UUID
    trigger_type: str
    analysis_mode: LLMAnalysisMode
    apply_results: bool
    status: str
    scheduled_for: date | None
    window_start: datetime
    window_end: datetime
    report_text: str | None
    report_json: dict[str, Any]
    input_tokens: int
    output_tokens: int
    cost_usd: float
    applied_at: datetime | None
    created: bool = False
