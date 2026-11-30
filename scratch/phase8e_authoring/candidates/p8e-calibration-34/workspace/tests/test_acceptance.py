"""Acceptance test suite for HTTP Content Negotiation."""

import pytest
from src.content_negotiator import ContentNegotiator

def test_exact_preferred_media_type():
    negotiator = ContentNegotiator(["application/json", "text/html", "application/xml"])
    res = negotiator.negotiate("text/html;q=0.9, application/json;q=0.8")
    assert res == "text/html"

def test_quality_factor_weighting_with_wildcards():
    negotiator = ContentNegotiator(["application/json", "text/html", "image/png"])
    # Full wildcard at q=0.5, text wildcard at q=0.7, json at q=0.9
    header = "*/*;q=0.5, text/*;q=0.7, application/json;q=0.9"
    res = negotiator.negotiate(header)
    assert res == "application/json"

def test_specificity_tie_breaking():
    negotiator = ContentNegotiator(["text/html", "text/plain"])
    # text/html is more specific than text/* even at same q
    header = "text/*;q=0.8, text/html;q=0.8"
    res = negotiator.negotiate(header)
    assert res == "text/html"

def test_empty_accept_defaults_to_first_supported():
    negotiator = ContentNegotiator(["application/json", "text/html"])
    assert negotiator.negotiate("") == "application/json"
    assert negotiator.negotiate(None) == "application/json"
