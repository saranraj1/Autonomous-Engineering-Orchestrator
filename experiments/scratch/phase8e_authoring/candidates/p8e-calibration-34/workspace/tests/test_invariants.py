"""Invariant boundary tests for Content Negotiation."""

import pytest
from src.media_type import MediaType, MalformedMediaTypeError
from src.content_negotiator import ContentNegotiator, NotAcceptableError

def test_malformed_media_type_syntax_rejected():
    with pytest.raises(MalformedMediaTypeError):
        MediaType.parse("invalid_mime_without_slash")

def test_out_of_range_quality_factor_rejected():
    with pytest.raises(MalformedMediaTypeError):
        MediaType.parse("application/json;q=1.5")

def test_incompatible_media_types_raise_not_acceptable():
    negotiator = ContentNegotiator(["application/json", "application/xml"])
    with pytest.raises(NotAcceptableError):
        negotiator.negotiate("image/jpeg, audio/mp3")

def test_explicitly_rejected_quality_factor_zero():
    negotiator = ContentNegotiator(["application/json"])
    with pytest.raises(NotAcceptableError):
        negotiator.negotiate("application/json;q=0.0")
