from base64 import b64decode, b64encode
from threading import Lock
from typing import TypedDict

from langgraph.checkpoint.base import (
    WRITES_IDX_MAP, BaseCheckpointSaver, CheckpointTuple, get_checkpoint_id, get_checkpoint_metadata, writes_sort_key,
)
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.models import WorkflowCheckpoint


class ApprovalCheckpoint(BaseCheckpointSaver):
    """Synchronous, latest-only saver for the linear approval graph.

    LangGraph can call saver methods from worker threads. Stage those writes under
    a mutex and flush from the request transaction after the graph returns.
    The caller holds the run row lock from load through commit.
    """

    def __init__(self, thread_id, snapshot=None):
        super().__init__()
        self.thread_id = thread_id
        self.snapshots = {snapshot["id"]: snapshot} if snapshot else {}
        self.writes = {
            snapshot["id"]: {(row[0], row[1]): row for row in snapshot["writes"]}
        } if snapshot else {}
        self.lock = Lock()

    def _config(self, identity=None):
        config = {"thread_id": self.thread_id, "checkpoint_ns": ""}
        if identity:
            config["checkpoint_id"] = identity
        return {"configurable": config}

    def _check_thread(self, config):
        fields = config["configurable"]
        if fields["thread_id"] != self.thread_id or fields.get("checkpoint_ns", ""):
            raise ValueError("Unexpected approval checkpoint thread")

    def _pack(self, value):
        kind, data = self.serde.dumps_typed(value)
        return [kind, b64encode(data).decode("ascii")]

    def _unpack(self, packed):
        return self.serde.loads_typed((packed[0], b64decode(packed[1], validate=True)))

    def get_tuple(self, config):
        self._check_thread(config)
        with self.lock:
            identity = get_checkpoint_id(config) or max(self.snapshots, default=None)
            snapshot = self.snapshots.get(identity)
            if snapshot is None:
                return None
            writes = self.writes.get(identity, {}).values()
            ordered = sorted(writes, key=lambda row: writes_sort_key(row[4], row[0], row[1]))
            return CheckpointTuple(
                self._config(identity), self._unpack(snapshot["checkpoint"]), self._unpack(snapshot["metadata"]),
                self._config(snapshot["parent"]) if snapshot["parent"] in self.snapshots else None,
                [(row[0], row[2], self._unpack(row[3])) for row in ordered],
            )

    def put(self, config, checkpoint, metadata, new_versions):
        self._check_thread(config)
        identity = checkpoint["id"]
        with self.lock:
            self.snapshots[identity] = {
                "id": identity, "checkpoint": self._pack(checkpoint),
                "metadata": self._pack(get_checkpoint_metadata(config, metadata)), "parent": get_checkpoint_id(config),
            }
        return self._config(identity)

    def put_writes(self, config, writes, task_id, task_path=""):
        self._check_thread(config)
        with self.lock:
            stored = self.writes.setdefault(get_checkpoint_id(config), {})
            for index, (channel, value) in enumerate(writes):
                index = WRITES_IDX_MAP.get(channel, index)
                key = (task_id, index)
                if index < 0 or key not in stored:
                    stored[key] = [task_id, index, channel, self._pack(value), task_path]

    def list(self, config, *, filter=None, before=None, limit=None):
        config = config or self._config()
        self._check_thread(config)
        with self.lock:
            identities = sorted(self.snapshots, reverse=True)
        remaining = limit
        for identity in identities:
            if remaining == 0:
                break
            if get_checkpoint_id(config) not in (None, identity):
                continue
            if before and identity >= get_checkpoint_id(before):
                continue
            item = self.get_tuple(self._config(identity))
            if filter and any(item.metadata.get(key) != value for key, value in filter.items()):
                continue
            yield item
            if remaining is not None:
                remaining -= 1

    def snapshot(self):
        with self.lock:
            identity = max(self.snapshots)
            return {**self.snapshots[identity], "writes": list(self.writes.get(identity, {}).values())}


class ApprovalState(TypedDict, total=False):
    run_id: str
    decision_id: str
    remaining: bool


def advance_approval_graph(db, run_id, decision_id=None, execute=None):
    persisted = db.get(WorkflowCheckpoint, run_id)
    saver = ApprovalCheckpoint(run_id, persisted.snapshot if persisted else None)

    def wait(state):
        return {"decision_id": interrupt({"run_id": state["run_id"], "status": "awaiting_approval"})}

    def apply(state):
        if execute is None or state["decision_id"] != decision_id:
            raise ValueError("Approval resume requires a server-verified decision")
        return {"remaining": execute(state["decision_id"])}

    graph = StateGraph(ApprovalState)
    graph.add_node("wait_for_approval", wait)
    graph.add_node("execute_approved_action", apply)
    graph.add_edge(START, "wait_for_approval")
    graph.add_edge("wait_for_approval", "execute_approved_action")
    graph.add_conditional_edges("execute_approved_action", lambda state: state["remaining"],
                                {True: "wait_for_approval", False: END})
    compiled = graph.compile(checkpointer=saver)
    config = {"configurable": {"thread_id": run_id}, "recursion_limit": 8}
    if decision_id and not persisted:
        raise ValueError("Missing approval checkpoint")
    result = compiled.invoke(Command(resume=decision_id) if decision_id else {"run_id": run_id},
                             config, durability="sync")
    snapshot = saver.snapshot()
    if persisted:
        persisted.snapshot = snapshot
    else:
        db.add(WorkflowCheckpoint(id=run_id, snapshot=snapshot))
    return bool(result.get("__interrupt__"))
