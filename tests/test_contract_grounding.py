"""Tests for Contract Grounding abstraction and deterministic rule extraction."""

import pytest
from src.discovery.contract_grounding import (
    ContractType,
    ContractGroundingItem,
    ContractGroundingContext,
    ContractGroundingExtractor,
)


def test_contract_grounding_item_serialization():
    item = ContractGroundingItem(
        source_file="auth/tokens.py",
        source_symbol="verify_token",
        contract_type=ContractType.ENCODING_PROTOCOL,
        statement="Must use base64url padding",
        line_range="10-25",
    )
    d = item.to_dict()
    assert d["source_file"] == "auth/tokens.py"
    assert d["source_symbol"] == "verify_token"
    assert d["contract_type"] == "ENCODING_PROTOCOL"
    assert d["statement"] == "Must use base64url padding"
    assert d["line_range"] == "10-25"


def test_contract_grounding_context_properties_and_prompt_formatting():
    empty_ctx = ContractGroundingContext()
    assert empty_ctx.item_count == 0
    assert empty_ctx.source_count == 0
    assert empty_ctx.to_prompt_section() == ""

    item1 = ContractGroundingItem(
        source_file="crypto.py",
        source_symbol="hash_fn",
        contract_type=ContractType.ENCODING_PROTOCOL,
        statement="Return lowercase hex string",
    )
    item2 = ContractGroundingItem(
        source_file="crypto.py",
        source_symbol="sign_fn",
        contract_type=ContractType.RETURN_TYPE,
        statement="Must return bool",
    )
    ctx = ContractGroundingContext(items=(item1, item2))
    assert ctx.item_count == 2
    assert ctx.source_count == 1
    prompt = ctx.to_prompt_section()
    assert "### CONTRACT & PROTOCOL GROUNDING EVIDENCE" in prompt
    assert "Return lowercase hex string" in prompt
    assert "Must return bool" in prompt


def test_contract_grounding_extractor_extracts_rules():
    criteria = [
        "Signatures must be returned as sha256 hex string",
        "Base64url decoding must handle unpadded inputs",
        "Must include X-Signature-256 header",
        "Mutate context dictionary in-place",
        "Truncate long text to max_len with suffix",
        "Return True if valid",
    ]
    ctx = ContractGroundingExtractor.extract_from_criteria(criteria, source_file="spec.py")
    assert ctx.item_count >= 6
    types = {item.contract_type for item in ctx.items}
    assert ContractType.ENCODING_PROTOCOL in types
    assert ContractType.HEADER_CONVENTION in types
    assert ContractType.MUTATION_SEMANTICS in types
    assert ContractType.BOUNDARY_CONDITION in types
    assert ContractType.RETURN_TYPE in types
