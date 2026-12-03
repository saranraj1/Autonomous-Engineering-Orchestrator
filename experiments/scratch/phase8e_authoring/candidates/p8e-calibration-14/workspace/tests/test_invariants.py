"""Invariant tests for event sourcing aggregate."""
import pytest
from src.aggregate_root import BankAccountAggregate, InsufficientFundsError

def test_insufficient_funds_raises_error_without_incrementing_sequence():
    acct = BankAccountAggregate("acc_inv")
    ev = acct.deposit(20.0)
    acct.apply(ev)
    assert acct.sequence == 1
    
    with pytest.raises(InsufficientFundsError):
        acct.withdraw(50.0)
        
    assert acct.sequence == 1
    assert acct.balance == 20.0
