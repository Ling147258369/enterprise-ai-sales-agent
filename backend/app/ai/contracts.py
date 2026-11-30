import json
import re
from typing import Literal, TypedDict
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.core.exceptions import fail
from app.sales.contracts import SALES_INTENTS, FollowupRequest, SalesIntent, VisitRequest

Intent = Literal["customer_analysis", "knowledge_qa", "combined_query"] | SalesIntent


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=1000)
    intent: Intent | None = None
    customer_id: UUID | None = None
    conversation_id: UUID | None = None
    opportunity_id: UUID | None = None
    visit: VisitRequest | None = None
    followup: FollowupRequest | None = None
    context_kind: Literal["customers", "contacts", "opportunities", "activities", "tasks"] | None = None
    context_id: UUID | None = None
    personal_focus: Literal["today", "yesterday", "performance"] | None = None
    knowledge_document_id: UUID | None = None

    @model_validator(mode="after")
    def matching_request(self):
        if bool(self.context_kind) != bool(self.context_id) or (self.context_id and self.intent == "knowledge_qa"):
            raise ValueError("业务上下文需提供有效的记录类型和 ID")
        if self.personal_focus and (self.intent != "customer_analysis" or self.customer_id or self.context_id):
            raise ValueError("个人分析不接受外部客户或记录参数")
        if self.knowledge_document_id and self.intent != "knowledge_qa":
            raise ValueError("指定文档仅用于产品知识问答")
        if (self.visit and self.intent != "visit_preparation"
                or self.followup and self.intent not in SALES_INTENTS - {"visit_preparation"}
                or self.opportunity_id and self.intent not in SALES_INTENTS):
            raise ValueError("业务输入需与工作流类型一致")
        return self


class SearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=1000)
    top_k: int | None = Field(None, ge=1, le=10)


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_id: UUID


class Classification(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    intent: Intent
    customer_name: str | None = Field(None, max_length=200)


class Line(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    category: Literal["需求", "商机", "跟进", "产品知识", "风险", "建议", "产品匹配", "待确认"]
    kind: Literal["fact", "inference", "recommendation", "gap"]
    text: str = Field("", max_length=800)
    source_ids: list[str] = Field(max_length=5)
    quote_index: int | None = Field(None, ge=1)
    priority: Literal["高", "中", "低"] | None = None

    @field_validator("source_ids")
    @classmethod
    def unique_ids(cls, ids):
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate sources")
        return ids


class SalesAgentState(TypedDict, total=False):
    user_id: str
    conversation_id: str
    run_id: str
    user_query: str
    intent: Intent | None
    customer_name: str
    customer_id: str | None
    customer_context: dict
    candidates: list[dict]
    retrieved_chunks: list[dict]
    evidence: dict[str, dict]
    sections: list[dict]
    answer: str
    execution_status: str
    workflow_request: dict
    sales_result: dict
    intent_explicit: bool
    coordinated_visit: bool
    opportunity_lookup: bool
    agent_results: dict[str, dict]
    delegation_count: int


def unwrap_json(raw):
    raw = raw.strip()
    lines = raw.splitlines()
    if len(lines) >= 3 and lines[0].casefold() in {"```json", "```"} and lines[-1] == "```":
        return "\n".join(lines[1:-1])
    return raw


def parsed_classification(raw):
    try:
        return Classification.model_validate_json(unwrap_json(raw))
    except ValidationError:
        fail(502, "MODEL_OUTPUT_INVALID", "模型未返回可识别的意图结构")


ANSWER_START = re.compile(r'^\s*(?:```(?:json)?\s*)?\{\s*"sections"\s*:\s*\[', re.IGNORECASE)


def answer_stream(parts):
    """Yield complete JSON objects as the provider streams the sections array."""
    buffer, offset, count = "", None, 0
    decoder = json.JSONDecoder()
    for part in parts:
        buffer += part
        if len(buffer) > 24_000:
            fail(502, "MODEL_OUTPUT_INVALID", "模型输出超出处理限制")
        if offset is None:
            prefix = ANSWER_START.match(buffer)
            if not prefix:
                continue
            offset = prefix.end()
        while offset < len(buffer):
            start = len(buffer) - len(buffer[offset:].lstrip())
            if start >= len(buffer) or buffer[start] == "]":
                break
            if count:
                if buffer[start] != ",":
                    break
                start = len(buffer) - len(buffer[start + 1:].lstrip())
            try:
                section, end = decoder.raw_decode(buffer, start)
            except json.JSONDecodeError:
                break
            if not isinstance(section, dict):
                fail(502, "MODEL_OUTPUT_INVALID", "模型未返回有效的分析结构")
            offset, count = end, count + 1
            yield section
    try:
        result = json.loads(unwrap_json(buffer))
        if not isinstance(result, dict) or set(result) != {"sections"} or not isinstance(result["sections"], list):
            raise ValueError()
        if len(result["sections"]) != count:
            raise ValueError()
    except ValueError:
        fail(502, "MODEL_OUTPUT_INVALID", "模型未返回完整的分析结构")


def validate_line(raw, evidence, intent):
    try:
        line = Line.model_validate(raw)
    except ValidationError:
        fail(502, "MODEL_OUTPUT_INVALID", "模型未返回有效的分析结构")
    sources = [evidence[key] for key in line.source_ids if key in evidence]
    if len(sources) != len(line.source_ids):
        fail(502, "UNVERIFIED_CITATION", "模型返回了无法验证的来源，请重试")
    if line.kind == "gap":
        return {"category": line.category, "kind": "gap", "text": "现有资料不足，请核实相关信息。",
                "citations": []}
    if not sources:
        fail(502, "UNVERIFIED_CITATION", "分析结论缺少证据，请重试")
    body = line.text
    if line.kind == "fact":
        if line.category == "产品知识" and any(source["kind"] != "knowledge" for source in sources):
            fail(502, "UNVERIFIED_PRODUCT_CLAIM", "产品事实需要知识库文档来源")
        if len(sources) > 1:
            if intent == "knowledge_qa" or line.quote_index is not None:
                fail(502, "UNVERIFIED_QUOTE", "原文编号需要唯一来源")
            # Render the cited evidence itself. The model's proposed multi-source paraphrase is discarded.
            limit = 800 // len(sources)
            body = "\n\n".join(source["text"][:limit].rstrip() for source in sources)
        else:
            origin = sources[0]
            if line.quote_index is not None:
                quotes = origin["quotes"]
                if line.quote_index > len(quotes):
                    fail(502, "UNVERIFIED_QUOTE", "模型引用了不存在的原文编号")
                body = quotes[line.quote_index - 1]
            elif not body or body not in origin["text"]:
                fail(502, "UNVERIFIED_QUOTE", "模型未引用可核对的原文，请重试")
    elif intent == "knowledge_qa":
        fail(502, "UNVERIFIED_PRODUCT_CLAIM", "产品知识答复须以文档原文为依据")
    elif not body:
        fail(502, "MODEL_OUTPUT_INVALID", "模型推断或建议正文为空")
    return {
        "category": line.category, "kind": line.kind, "text": body,
        "citations": [{key: value for key, value in source.items() if key not in {"text", "quotes"}}
                      for source in sources],
        "priority": (line.priority or "中") if line.kind == "recommendation" else None,
    }


def compact_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
