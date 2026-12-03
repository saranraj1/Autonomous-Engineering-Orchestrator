"""Invariant tests for versioned schema migration and dual-writing."""
from src.v1_schema import UserV1
from src.v2_schema import UserV2
from src.migration_adapter import MigrationAdapter

def test_single_word_name_handling_without_crash():
    adapt = MigrationAdapter()
    u1 = UserV1("u_mono", "Cher", "cher@music.com", "Beverly Hills")
    u2 = adapt.v1_to_v2(u1)
    assert u2.first_name == "Cher"
    assert u2.last_name == ""
    
    u1_back = adapt.v2_to_v1(u2)
    assert u1_back.name == "Cher"

def test_missing_address_components_handled_gracefully():
    adapt = MigrationAdapter()
    u2 = UserV2("u3", "John", "Doe", "jd@corp.com", "PO Box 123", "")
    u1 = adapt.v2_to_v1(u2)
    assert u1.address_str == "PO Box 123"
