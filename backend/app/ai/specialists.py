from app.ai.tracing import span
from time import monotonic
from typing import Literal

from pydantic import BaseModel, Field

from app.core.exceptions import DomainError

AgentName = Literal["customer_insight", "product_knowledge", "sales_workflow"]


class AgentTask(BaseModel):
    task_id: str
    conversation_id: str
    user_id: str
    task_type: str
    task_context: dict
    relevant_business_ids: dict[str, str]
    required_output_schema: str


class AgentResult(BaseModel):
    agent_name: AgentName
    task_id: str
    execution_status: Literal["completed", "failed"]
    result: dict = Field(default_factory=dict)
    evidence: list[dict] = Field(default_factory=list)
    citations: list[dict] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    execution_metadata: dict = Field(default_factory=dict)


def delegate(name: AgentName, task: AgentTask, action, publish, *, tool_name=None):
    with span("agent", name, parent_agent="supervisor", task_id=task.task_id, task_type=task.task_type):
        started = monotonic()
        publish(name, "running", tool_name=tool_name)
        try:
            fields = action(task)
        except Exception as exc:
            code = exc.code if isinstance(exc, DomainError) else "AGENT_FAILED"
            publish(name, "failed", duration_ms=round((monotonic() - started) * 1000),
                    error_code=code, tool_name=tool_name)
            raise
        result = AgentResult(
            agent_name=name, task_id=task.task_id, execution_status="completed",
            execution_metadata={"duration_ms": round((monotonic() - started) * 1000), "tool_name": tool_name},
            **fields,
        )
        publish(name, "completed", evidence_count=len(result.evidence) + len(result.citations),
                **result.execution_metadata)
        return result

