from app.db import sessions
from app.sales.approvals import expire_due_approvals
from .runs import clear_expired_results


if __name__ == "__main__":
    with sessions()() as db:
        count = expire_due_approvals(db)
        clear_expired_results(db)
    print(f"Expired approvals processed: {count}. Expired AI results pruned.")
