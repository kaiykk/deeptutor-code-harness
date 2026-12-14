"""Durable pre-dispatch reservations and atomic settlement in a shared ledger."""

import json
from dataclasses import dataclass
from decimal import Decimal
from threading import Event

from .ledger import Ledger


class RepoBudgetExceeded(Exception):
    pass


class GlobalBudgetExceeded(Exception):
    pass


def amount(value) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError("invalid price")
    value = Decimal(str(value))
    if not value.is_finite() or value < 0:
        raise ValueError("invalid price")
    return value


@dataclass(frozen=True)
class Receipt:
    """Variable-price adapters return the actual charge and a JSON-safe reference."""

    cost_usd: float
    result: object


class BudgetGuard:
    """Outstanding requests consume headroom, but only settled costs enter BatchSummary."""

    def __init__(self, ledger: Ledger):
        self.ledger = ledger
        self.halted = Event()

    def reserve(self, repo_id: str, key: str, cost_usd: float):
        price = amount(cost_usd)
        with self.ledger.transaction() as db:
            old = db.execute(
                "SELECT * FROM charges WHERE repo_id=? AND operation=?", (repo_id, key)
            ).fetchone()
            if old:
                if amount(old["price"]) != price:
                    raise ValueError("price changed for an existing operation")
                return old["result"]
            row = db.execute("SELECT * FROM repos WHERE repo_id=?", (repo_id,)).fetchone()
            run = db.execute("SELECT * FROM run").fetchone()
            total = amount(row["cost_usd"]) + price
            used = amount(run["used"]) + price
            for pending in db.execute("SELECT repo_id,price FROM charges WHERE result IS NULL"):
                used += amount(pending["price"])
                if pending["repo_id"] == repo_id:
                    total += amount(pending["price"])
            if total > amount(row["max_cost_usd"]):
                raise RepoBudgetExceeded
            if self.halted.is_set() or used > amount(run["cap"]):
                self.halted.set()
                raise GlobalBudgetExceeded
            db.execute(
                "INSERT INTO charges(repo_id,operation,price) VALUES(?,?,?)",
                (repo_id, key, float(price)),
            )
            return None

    def settle(self, repo_id: str, key: str, receipt: Receipt) -> str:
        price = amount(receipt.cost_usd)
        result = json.dumps(receipt.result, allow_nan=False)
        with self.ledger.transaction() as db:
            charge = db.execute(
                "SELECT * FROM charges WHERE repo_id=? AND operation=?", (repo_id, key)
            ).fetchone()
            if charge is None:
                raise ValueError("unknown reservation")
            if charge["result"] is not None:
                return charge["result"]
            if price > amount(charge["price"]):
                raise ValueError("charge above authorized maximum")
            used = amount(db.execute("SELECT used FROM run").fetchone()[0]) + price
            total = amount(self.ledger.get(repo_id)["cost_usd"]) + price
            db.execute("UPDATE run SET used=?", (float(used),))
            db.execute(
                "UPDATE repos SET cost_usd=?, updated_at=CURRENT_TIMESTAMP WHERE repo_id=?",
                (float(total), repo_id),
            )
            db.execute(
                "UPDATE charges SET result=?,actual=? WHERE repo_id=? AND operation=?",
                (result, float(price), repo_id, key),
            )
            return result
