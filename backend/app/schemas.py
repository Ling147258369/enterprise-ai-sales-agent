from datetime import date, datetime, timezone
from decimal import Decimal
import re
from typing import Optional, Literal, Annotated
from uuid import UUID
from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    create_model,
    field_validator,
)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="after")
    @classmethod
    def normalize(cls, value, info):
        if isinstance(value, str) and info.field_name != "password":
            value = value.strip()
            if not value:
                raise ValueError("不得为空")
        if isinstance(value, datetime):
            try:
                value = value.astimezone(timezone.utc).replace(tzinfo=None)
            except OverflowError as exc:
                raise ValueError("超出数据库时间范围") from exc
        if isinstance(value, date) and value.year < 1000:
            raise ValueError("超出数据库日期范围")
        return value


Name = Annotated[str, Field(min_length=1, max_length=200)]
Text = Annotated[str, Field(max_length=10000)]
Role = Literal["sales", "manager", "admin"]
Stage = Literal["needs_confirmed", "solution", "negotiation", "won", "lost"]
Status = Literal["open", "in_progress", "done", "cancelled"]
Kind = Literal["meeting", "call", "email", "note", "visit"]


def input_timestamp(value):
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})",
        value,
    ):
        raise ValueError("时间须使用带时区的 RFC 3339 格式，最多六位小数")
    return value


def decimal_scale(value):
    if value.as_tuple().exponent < -2:
        raise ValueError("金额最多保留两位小数")
    return value


Timestamp = Annotated[AwareDatetime, BeforeValidator(input_timestamp)]
Amount = Annotated[
    Decimal,
    Field(ge=0, max_digits=18, decimal_places=2, allow_inf_nan=False),
    AfterValidator(decimal_scale),
]


class Login(Input):
    email: EmailStr
    password: Annotated[str, Field(min_length=1, max_length=256)]


class UserCreate(Input):
    email: EmailStr
    password: Annotated[str, Field(min_length=12, max_length=256)]
    display_name: Annotated[str, Field(min_length=1, max_length=80)]
    role: Role = "sales"
    manager_id: Optional[UUID] = None


class UserPatch(Input):
    version: Annotated[int, Field(strict=True, ge=1)]
    display_name: Optional[Annotated[str, Field(min_length=1, max_length=80)]] = None
    password: Optional[Annotated[str, Field(min_length=12, max_length=256)]] = None
    role: Optional[Role] = None
    manager_id: Optional[UUID] = None
    is_active: Optional[Annotated[bool, Field(strict=True)]] = None


class CustomerCreate(Input):
    name: Name
    industry: Optional[Annotated[str, Field(max_length=80)]] = None
    summary: Optional[Text] = None
    owner_id: Optional[UUID] = None


class ContactCreate(Input):
    name: Annotated[str, Field(min_length=1, max_length=100)]
    title: Optional[Annotated[str, Field(max_length=100)]] = None
    email: Optional[EmailStr] = None
    phone: Optional[Annotated[str, Field(max_length=40)]] = None


class OpportunityCreate(Input):
    customer_id: UUID
    title: Name
    amount: Amount = Decimal("0.00")
    owner_id: Optional[UUID] = None
    expected_close_date: Optional[date] = None
    notes: Optional[Text] = None


class ActivityCreate(Input):
    customer_id: UUID
    opportunity_id: Optional[UUID] = None
    type: Kind = "meeting"
    content: Annotated[str, Field(min_length=1, max_length=30000)]
    occurred_at: Timestamp


class TaskCreate(Input):
    customer_id: UUID
    opportunity_id: Optional[UUID] = None
    source_activity_id: Optional[UUID] = None
    title: Name
    description: Optional[Text] = None
    assignee_id: UUID
    due_at: Timestamp
    priority: Literal["high", "medium", "low"] = "medium"


class Version(Input):
    version: Annotated[int, Field(strict=True, ge=1)]


class ActivityStatusChange(Version):
    status: Status
    content: Optional[Annotated[str, Field(min_length=1, max_length=30000)]] = None


class SalesGoalPut(Input):
    version: Annotated[int, Field(strict=True, ge=0)]
    amount: Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]


class StageChange(Version):
    stage: Stage
    reason: Optional[Annotated[str, Field(min_length=1, max_length=1000)]] = None


class StatusChange(Version):
    status: Status
    reason: Optional[Annotated[str, Field(min_length=1, max_length=1000)]] = None


class PermissionCheck(Input):
    action: Literal["read", "write", "manage_users"]
    entity_type: Literal["customers", "contacts", "opportunities", "activities", "tasks", "users"]
    entity_id: Optional[UUID] = None


def patch(name, source, allowed):
    fields = {k: (Optional[v.rebuild_annotation()], None) for k, v in source.model_fields.items() if k in allowed}
    return create_model(name, __base__=Version, **fields)


CustomerPatch = patch("CustomerPatch", CustomerCreate, {"name", "industry", "summary", "owner_id"})
ContactPatch = patch("ContactPatch", ContactCreate, {"name", "title", "email", "phone"})
OpportunityPatch = patch("OpportunityPatch", OpportunityCreate, {"title", "amount", "owner_id", "expected_close_date", "notes"})
ActivityPatch = patch("ActivityPatch", ActivityCreate, {"content", "type", "occurred_at"})
TaskPatch = patch("TaskPatch", TaskCreate, {"title", "description", "assignee_id", "due_at", "priority"})


def values(schema):
    result = schema.model_dump(exclude_unset=True)
    for key, value in result.items():
        if isinstance(value, UUID):
            result[key] = str(value)
    return result
