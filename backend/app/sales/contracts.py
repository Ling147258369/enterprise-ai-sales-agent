from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas import Input, Kind, Name, Stage, Text, Timestamp, Version

SalesIntent = Literal["visit_preparation", "meeting_summary", "sales_followup", "email_draft", "action_proposal"]
SALES_INTENTS = frozenset(SalesIntent.__args__)
MailType = Literal["thanks", "product_materials", "technical", "pricing", "questions", "meeting"]
ActionType = Literal["create_followup_task", "update_opportunity_stage", "update_opportunity_notes", "create_activity"]
ApprovalStatus = Literal["pending", "approved", "rejected", "executing", "executed", "failed", "cancelled", "expired"]
Priority = Literal["high", "medium", "low"]
Short = Annotated[str, Field(min_length=1, max_length=300)]
Quote = Annotated[str, Field(min_length=1, max_length=500)]
ShortList = Annotated[list[Short], Field(max_length=8)]
Quotes = Annotated[list[Quote], Field(max_length=8)]


class VisitRequest(Input):
    visit_date: date | None = None
    objective: Annotated[str, Field(max_length=600)] | None = None
    format: Literal["onsite", "video", "phone", "other"] | None = None
    duration_minutes: int | None = Field(None, ge=5, le=480)
    attendees: ShortList = Field(default_factory=list)
    notes: Annotated[str, Field(max_length=600)] | None = None


class FollowupRequest(Input):
    meeting_content: Annotated[str, Field(max_length=6000)] | None = None
    activity_id: UUID | None = None
    email_type: MailType = "thanks"

    @model_validator(mode="after")
    def one_source(self):
        if bool(self.meeting_content) == bool(self.activity_id):
            raise ValueError("请输入会议记录或选择一条 CRM 沟通记录")
        return self


class Structured(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProductMatch(Structured):
    source_id: str = Field(max_length=12)
    quote: Quote
    need: Short
    rationale: Short
    conditions: Short


class AgendaItem(Structured):
    topic: Short
    discussion: Short


class HistoricalFact(Structured):
    source_id: str = Field(max_length=12)
    quote: Quote


class VisitPreparationResult(Structured):
    primary_objective: Short
    secondary_objectives: ShortList
    confirmation_points: ShortList
    expected_outcome: Short
    products: list[ProductMatch] = Field(max_length=5)
    agenda: list[AgendaItem] = Field(min_length=1, max_length=8)
    questions: ShortList
    risks: ShortList
    next_steps: ShortList
    unknowns: ShortList
    history_facts: list[HistoricalFact] = Field(default_factory=list, max_length=8)


class MeetingExtractionResult(Structured):
    topic: Quote | None = None
    meeting_time: Quote | None = None
    attendees: Quotes = Field(default_factory=list)
    needs: Quotes = Field(default_factory=list)
    concerns: Quotes = Field(default_factory=list)
    technical_requirements: Quotes = Field(default_factory=list)
    budget: Quote | None = None
    purchasing_timeline: Quote | None = None
    decision_process: Quote | None = None
    confirmed: Quotes = Field(default_factory=list)
    open_questions: Quotes = Field(default_factory=list)
    objections: Quotes = Field(default_factory=list)
    risks: Quotes = Field(default_factory=list)
    commitments: Quotes = Field(default_factory=list)
    next_actions: Quotes = Field(default_factory=list)
    inferences: ShortList = Field(default_factory=list)


class ActionSuggestion(Structured):
    action_type: ActionType
    title: Short
    evidence: Quote
    reason: Short
    description: Annotated[str, Field(max_length=1000)] | None = None
    priority: Priority = "medium"
    assignee_id: UUID | None = None
    due_at: str | None = Field(None, max_length=40)
    stage: Stage | None = None


class FollowupResult(Structured):
    priority: Priority
    recommended_timing: Short
    channel: Literal["email", "phone", "meeting", "other"]
    discussion_points: ShortList
    materials: ShortList
    open_questions: ShortList
    opportunity_risks: ShortList
    recipient_ids: list[UUID] = Field(max_length=5)
    include_meeting_invite: bool = False
    email_focus: list[Literal["deployment", "technical", "evaluation", "scope", "procurement", "timeline", "decision"]] = (
        Field(default_factory=list, max_length=4)
    )
    actions: list[ActionSuggestion] = Field(max_length=10)


class TaskParameters(Input):
    title: Name
    description: Text | None = None
    assignee_id: UUID | None = None
    due_at: Timestamp | None = None
    priority: Priority = "medium"


class StageParameters(Input):
    stage: Stage
    reason: Annotated[str, Field(min_length=1, max_length=1000)] | None = None


class NotesParameters(Input):
    notes: Text


class ActivityParameters(Input):
    type: Kind = "meeting"
    content: Annotated[str, Field(min_length=1, max_length=6000)]
    occurred_at: Timestamp | None = None


PARAMETERS = {
    "create_followup_task": TaskParameters,
    "update_opportunity_stage": StageParameters,
    "update_opportunity_notes": NotesParameters,
    "create_activity": ActivityParameters,
}


class ApprovalEdit(Version):
    parameters: dict


class ApprovalConfirmation(Version):
    payload_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class ApprovalRejection(Version):
    reason: Annotated[str, Field(max_length=1000)]


class EmailDraft(Structured):
    subject: Annotated[str, Field(min_length=1, max_length=200)]
    body: Annotated[str, Field(min_length=1, max_length=8000)]


class WorkflowEdit(Version):
    visit_plan: VisitPreparationResult | None = None
    email_draft: EmailDraft | None = None

    @model_validator(mode="after")
    def one_draft(self):
        if (self.visit_plan is None) == (self.email_draft is None):
            raise ValueError("请选择一项草稿修改")
        return self
