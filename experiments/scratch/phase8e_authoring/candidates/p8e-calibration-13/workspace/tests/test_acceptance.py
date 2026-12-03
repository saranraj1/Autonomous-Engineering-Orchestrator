"""Acceptance tests for versioned schema migration and dual-writing."""
from src.v1_schema import UserV1
from src.v2_schema import UserV2
from src.migration_adapter import MigrationAdapter
from src.dual_writer import DualWriter
from src.schema_facade import SchemaFacade

def test_dual_write_and_bi_directional_query():
    s1, s2 = {}, {}
    adapt = MigrationAdapter()
    writer = DualWriter(s1, s2, adapt)
    facade = SchemaFacade(writer)
    
    # 1. Write legacy V1 record
    u1 = UserV1("u1", "Grace Hopper", "grace@navy.mil", "100 Main St, Arlington")
    facade.save_v1(u1)
    
    # Query modern V2
    u2_res = facade.get_user_v2("u1")
    assert u2_res is not None
    assert u2_res.first_name == "Grace"
    assert u2_res.last_name == "Hopper"
    assert u2_res.city == "Arlington"
    
    # 2. Write modern V2 record
    u2 = UserV2("u2", "Alan", "Turing", "alan@bletchley.uk", "42 Code Ln", "Milton Keynes")
    facade.save_v2(u2)
    
    # Query legacy V1
    u1_res = facade.get_user_v1("u2")
    assert u1_res is not None
    assert u1_res.name == "Alan Turing"
    assert "Milton Keynes" in u1_res.address_str
    assert len(writer.divergences) == 0
