import pytest
from src.journal import SagaJournal
from src.step import SagaStep
from src.coordinator import SagaCoordinator
from src.inventory_service import InventoryService

class ReserveStep(SagaStep):
    def __init__(self, inv_svc, item_id, qty):
        super().__init__("reserve_step")
        self.inv_svc = inv_svc
        self.item_id = item_id
        self.qty = qty
        self.token = None

    def execute(self, ctx):
        self.token = self.inv_svc.reserve(self.item_id, self.qty)
        ctx["token"] = self.token
        return ctx

    def compensate(self, ctx):
        if self.token:
            self.inv_svc.cancel_reservation(self.token)

class PaymentStep(SagaStep):
    def __init__(self, inv_svc, account, amount, fail=False):
        super().__init__("payment_step")
        self.inv_svc = inv_svc
        self.account = account
        self.amount = amount
        self.fail = fail

    def execute(self, ctx):
        if self.fail:
            raise RuntimeError("Payment gateway timeout")
        self.inv_svc.debit(self.account, self.amount)
        return ctx

    def compensate(self, ctx):
        self.inv_svc.refund(self.account, self.amount)

def test_reverse_topological_compensation_order():
    journal = SagaJournal()
    coord = SagaCoordinator(journal)
    inv = InventoryService()
    coord.add_step(ReserveStep(inv, "item-100", 2))
    coord.add_step(PaymentStep(inv, "acc-99", 50, fail=False))
    # Step 3 fails
    class FailingStep(SagaStep):
        def __init__(self):
            super().__init__("delivery_step")
        def execute(self, ctx):
            raise ValueError("Delivery address invalid")
        def compensate(self, ctx):
            pass

    coord.add_step(FailingStep())
    ok = coord.run({})
    assert ok is False
    # Must compensate PaymentStep first, then ReserveStep
    assert coord.compensation_trace == ["payment_step", "reserve_step"]
    assert len(inv.reservations) == 0
    assert inv.balances.get("acc-99", 0) == 0
