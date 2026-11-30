from app.ai.tracing import traced
from datetime import datetime, timedelta, timezone

from app.core.exceptions import fail
from app.db import utcnow
from app.models import Activity, Customer, Opportunity, Task
from app.repositories import Repository, overdue_opportunity
from app.services import CRMService

GROUPS = {
    "contacts": ("name", "title"),
    "opportunities": ("title", "stage", "amount", "currency", "expected_close_date"),
    "activities": ("type", "occurred_at", "content", "status", "visit_result"),
    "tasks": ("title", "status", "due_at", "completed_at"),
}


class CRMTools:
    """UUID inputs; CRMService enforces actor scope and opaque 404 errors on each read."""

    def __init__(self, db, actor, request_id):
        self.service = CRMService(db, actor, request_id)

    @traced("tool", "get_customer_profile")
    def get_customer_profile(self, customer_id):
        row = self.service.get("customers", customer_id)
        if row["archived_at"]:
            fail(404, "NOT_FOUND", "客户不存在或不可访问")
        owners = self.service.assignable(customer_id)["items"]
        owner = next((item["display_name"] for item in owners if item["id"] == row["owner_id"]), None)
        return {key: row[key] for key in ("id", "name", "industry", "version")} | {
            "owner": owner, "summary": (row["summary"] or "")[:500],
        }

    def _list(self, kind, customer_id, limit):
        return self.service.list(kind, {"customer_id": customer_id}, limit, None)

    @traced("tool", "list_customer_contacts")
    def list_customer_contacts(self, customer_id):
        return self._list("contacts", customer_id, 5)

    @traced("tool", "list_customer_opportunities")
    def list_customer_opportunities(self, customer_id):
        return self._list("opportunities", customer_id, 10)

    @traced("tool", "list_customer_activities")
    def list_customer_activities(self, customer_id):
        rows = self.service.customer_activity_history(customer_id, 9)
        return {"items": rows[:8], "next_cursor": len(rows) > 8}

    @traced("tool", "list_customer_tasks")
    def list_customer_tasks(self, customer_id):
        rows = self._list("tasks", customer_id, 10)
        for status in ("open", "in_progress", "done"):
            extras = self.service.list("tasks", {"customer_id": customer_id, "status": status}, 3, None)
            existing = {item["id"] for item in rows["items"]}
            rows["items"].extend(item for item in extras["items"] if item["id"] not in existing)
        return rows

    @traced("tool", "get_customer_context")
    def get_customer_context(self, customer_id, selected=None):
        profile = self.get_customer_profile(customer_id)
        result = {"profile": profile, "limited": []}
        tools = {
            "contacts": self.list_customer_contacts, "opportunities": self.list_customer_opportunities,
            "activities": self.list_customer_activities, "tasks": self.list_customer_tasks,
        }
        for kind, tool in tools.items():
            page = tool(customer_id)
            if selected and selected.get("context_kind") == kind:
                identity = selected["context_id"]
                context = self.service.sales_context(kind, identity)
                if context["customer_id"] != customer_id:
                    fail(409, "SOURCE_CHANGED", "所选业务记录已变更")
                row = self.service.get(kind, identity)
                page["items"] = [row, *(item for item in page["items"] if item["id"] != identity)]
            result[kind] = [
                {key: ((row.get(key) or "")[:700] if key in ("content", "visit_result") else row.get(key))
                 for key in ("id", "version", *GROUPS[kind])} for row in page["items"]
            ]
            if page["next_cursor"]:
                result["limited"].append(kind)
        profile["opportunity_count"] = self.service.customer_opportunity_count(customer_id)
        profile["latest_activity_at"] = result["activities"][0]["occurred_at"] if result["activities"] else None
        if profile["latest_activity_at"]:
            latest = datetime.fromisoformat(profile["latest_activity_at"])
            profile["days_since_activity"] = max(0, (datetime.now(timezone.utc) - latest).days)
        return result


def crm_evidence(context):
    kinds = {"contacts": "联系人", "opportunities": "商机", "activities": "沟通记录", "tasks": "跟进任务"}
    labels = {
        "name": "名称", "industry": "行业", "owner": "负责人", "summary": "简介",
        "opportunity_count": "当前商机数量", "latest_activity_at": "最近沟通",
        "days_since_activity": "距最近沟通天数",
        "title": "职务或标题", "stage": "阶段", "amount": "金额", "currency": "货币",
        "expected_close_date": "预计结单", "type": "类型", "occurred_at": "发生时间", "content": "内容",
        "visit_result": "拜访结果",
        "status": "状态", "due_at": "截止时间", "completed_at": "完成时间",
    }
    values = {
        "needs_confirmed": "需求确认", "solution": "方案沟通", "negotiation": "商务谈判",
        "won": "已成交", "lost": "已失败", "open": "待处理", "in_progress": "进行中",
        "done": "已完成", "cancelled": "已取消", "meeting": "会议", "call": "电话", "visit": "拜访",
        "email": "邮件", "note": "备注",
    }

    def evidence(row, kind, label):
        fields = row.keys() - {"id", "version"}
        text = "\n".join(
            f"{labels[key]}：{values.get(row[key], row[key]) if row[key] is not None and row[key] != '' else '暂无记录'}"
            for key in labels if key in fields
        )
        return {
            "kind": "crm", "entity": kind, "id": row["id"], "version": row["version"],
            "customer_id": context["profile"]["id"], "title": label, "text": text,
        }

    result = [evidence(context["profile"], "customers", "客户概况")]
    # Interleave high-signal groups before applying the model context budget.
    keys = ("activities", "opportunities", "tasks", "contacts")
    for index in range(max(len(context[key]) for key in keys)):
        for key in keys:
            if index < len(context[key]):
                result.append(evidence(context[key][index], key, kinds[key]))
    return result


def personal_evidence(db, actor, focus):
    if actor.role != "sales":
        fail(403, "FORBIDDEN", "仅销售人员可发起个人分析")
    now = utcnow()
    local = now + timedelta(hours=8)
    today = local.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(hours=8)
    tomorrow = today + timedelta(days=1)

    def scoped(model):
        return Repository(db, model, actor).query().where(model.archived_at.is_(None), Customer.archived_at.is_(None))

    tasks, visits, deals = scoped(Task), scoped(Activity), scoped(Opportunity)
    if focus == "yesterday":
        yesterday = today - timedelta(days=1)
        queries = [
            ("activities", "昨日沟通", visits.where(Activity.status == "done", Activity.occurred_at >= yesterday,
                                                   Activity.occurred_at < today).order_by(Activity.occurred_at.desc())),
            ("tasks", "昨日任务", tasks.where(Task.status == "done", Task.updated_at >= yesterday,
                                            Task.updated_at < today).order_by(Task.updated_at.desc())),
        ]
    elif focus == "performance":
        queries = [("opportunities", "当前商机", deals.order_by(Opportunity.updated_at.desc()))]
    else:
        queries = [
            ("tasks", "今日待办与逾期", tasks.where(Task.status.in_(("open", "in_progress")),
                                                  Task.due_at < tomorrow).order_by(Task.due_at)),
            ("activities", "今日拜访", visits.where(Activity.type == "visit", Activity.status.in_(("open", "in_progress")),
                                                   Activity.occurred_at >= today,
                                                   Activity.occurred_at < tomorrow).order_by(Activity.occurred_at)),
            ("opportunities", "预计日期已过", deals.where(overdue_opportunity()).order_by(Opportunity.expected_close_date)),
        ]

    def excerpt(kind, row):
        if kind == "tasks":
            return f"{row.title} | {row.status} | {row.due_at.isoformat()} UTC | {row.priority}"
        if kind == "activities":
            return f"{row.type} | {row.status} | {row.occurred_at.isoformat()} UTC\n{(row.visit_result or row.content)[:320]}"
        return f"{row.title} | {row.stage} | 预计成交日 {row.expected_close_date or '未知'}"

    return [{"kind": "crm", "entity": kind, "id": row.id, "version": row.version,
             "customer_id": row.customer_id, "title": label, "text": excerpt(kind, row)}
            for kind, label, query in queries for row in db.scalars(query.limit(6)).all()]

