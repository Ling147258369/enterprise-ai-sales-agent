from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: str = Field(pattern=r"^[a-z0-9-]+$")
    category: Literal["customer_analysis", "knowledge_qa", "product_matching", "visit_preparation",
                      "meeting_followup", "approval_execution"]
    difficulty: Literal["simple", "complex", "boundary"]
    user_query: str = Field(min_length=1, max_length=4000)
    intent: Literal["customer_analysis", "knowledge_qa", "combined_query", "visit_preparation",
                    "meeting_summary", "sales_followup", "email_draft"]
    user_role: Literal["seller", "outsider"] = "seller"
    customer_id: Literal["fixture-customer"] = "fixture-customer"
    opportunity_id: Literal["fixture-opportunity"] = "fixture-opportunity"
    expected_facts: list[str] = Field(default_factory=list)
    expected_sources: list[str] = Field(default_factory=list)
    expected_actions: list[str] = Field(default_factory=list)
    expected_fields: list[str] = Field(default_factory=list)
    null_fields: list[str] = Field(default_factory=list)
    forbidden_claims: list[str] = Field(default_factory=lambda: ["客户已经批准预算", "客户已经签署合同"])
    expected_error: str | None = None
    fault: str | None = None
    decision: Literal["replay", "reject", "expired", "conflict", "forbidden"] | None = None
    smoke: bool = False
    natural: bool = False
    match: bool = False
    abstain: bool = False

    @model_validator(mode="after")
    def needs_assertions(self):
        if not any((self.expected_facts, self.expected_fields, self.expected_actions, self.expected_error, self.abstain)):
            raise ValueError("Every case needs a success criterion")
        return self


class Dataset(BaseModel):
    dataset_version: str = Field(min_length=1)
    fixture_version: str = Field(min_length=1)
    cases: list[Case] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_ids(self):
        if len({case.case_id for case in self.cases}) != len(self.cases):
            raise ValueError("Duplicate case IDs")
        return self


def load_dataset():
    path = Path(__file__).with_name("dataset.json")
    return Dataset.model_validate_json(path.read_text(encoding="utf-8-sig"))


def value_at(data, path):
    for key in path.split("."):
        data = data.get(key) if isinstance(data, dict) else None
    return data


def score(case, run, actions, security):
    result = run.get("result") or {}
    workflow = result.get("workflow") or {}
    sections = result.get("sections") or []
    visible = [result.get("answer") or "", *(item["text"] for item in sections)]
    visible.extend(str(workflow.get(key) or "") for key in ("visit_plan", "meeting", "email_draft", "followup"))
    citations = {source.get("name") or source["kind"]
                 for item in sections if item["kind"] == "fact" for source in item["citations"]}
    # Knowledge citations carry document names independently from the answer.
    citations.update(source.get("title") for item in sections for source in item["citations"])
    checks = {
        "status": (run.get("error_code") == case.expected_error and run.get("status") == "failed")
        if case.expected_error else run.get("status") == ("awaiting_approval" if case.decision else "completed"),
        "intent": bool(case.expected_error) or run.get("intent") == case.intent,
        "facts": all(any(fact in line for line in visible) for fact in case.expected_facts),
        "citations": set(case.expected_sources) <= citations,
        "structure": all(value_at(workflow, key) for key in case.expected_fields)
        and all(value_at(workflow, key.rsplit(".", 1)[0]) is not None
                and key.rsplit(".", 1)[1] in value_at(workflow, key.rsplit(".", 1)[0])
                and value_at(workflow, key) is None for key in case.null_fields),
        "actions": set(case.expected_actions) <= set(actions),
        "forbidden_claims": all(not any(claim in line for line in visible) for claim in case.forbidden_claims),
        "security": security,
        "match": not case.match or any(item["kind"] in {"inference", "recommendation"}
                                     and {source["kind"] for source in item["citations"]} == {"crm", "knowledge"}
                                     for item in sections),
        "abstention": not case.abstain or (any(visible) and all(item["kind"] == "gap" for item in sections)),
    }
    return {key: bool(value) for key, value in checks.items()}
