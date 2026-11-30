"""Inventory reservation domain service."""
class InventoryService:
    def __init__(self):
        self.reservations = {}
        self.balances = {}

    def reserve(self, item_id: str, qty: int) -> str:
        token = f"tok_{item_id}_{qty}"
        self.reservations[token] = {"item_id": item_id, "qty": qty}
        return token

    def cancel_reservation(self, token: str):
        if token in self.reservations:
            del self.reservations[token]

    def debit(self, account: str, amount: int):
        self.balances[account] = self.balances.get(account, 0) - amount

    def refund(self, account: str, amount: int):
        self.balances[account] = self.balances.get(account, 0) + amount
