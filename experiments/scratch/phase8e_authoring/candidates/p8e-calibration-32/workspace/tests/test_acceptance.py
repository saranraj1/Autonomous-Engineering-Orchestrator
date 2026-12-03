"""Acceptance tests for DI Container lifecycle and scope management."""

import pytest
from src.service_descriptor import ServiceLifetime
from src.di_container import DIContainer

class IDatabase:
    pass

class SqlDatabase(IDatabase):
    def __init__(self):
        self.disposed = False
    def close(self):
        self.disposed = True

class IUserRepository:
    pass

class UserRepository(IUserRepository):
    def __init__(self, db: IDatabase):
        self.db = db

class IOrderService:
    pass

class OrderService(IOrderService):
    def __init__(self, repo: IUserRepository):
        self.repo = repo

def test_transient_lifetime_produces_fresh_instances():
    container = DIContainer()
    container.register(IDatabase, lambda sp: SqlDatabase(), ServiceLifetime.TRANSIENT)

    db1 = container.resolve(IDatabase)
    db2 = container.resolve(IDatabase)
    assert db1 is not db2

def test_singleton_lifetime_produces_identical_instance():
    container = DIContainer()
    container.register(IDatabase, lambda sp: SqlDatabase(), ServiceLifetime.SINGLETON)

    db1 = container.resolve(IDatabase)
    db2 = container.resolve(IDatabase)
    assert db1 is db2

def test_scoped_lifetime_respects_scope_boundary_and_disposal():
    container = DIContainer()
    container.register(IDatabase, lambda sp: SqlDatabase(), ServiceLifetime.SCOPED)

    with container.create_scope() as scope1:
        s1_db1 = scope1.resolve(IDatabase)
        s1_db2 = scope1.resolve(IDatabase)
        assert s1_db1 is s1_db2
        assert not s1_db1.disposed

    assert s1_db1.disposed

    with container.create_scope() as scope2:
        s2_db = scope2.resolve(IDatabase)
        assert s2_db is not s1_db1
