"""Authoritative Contract Grounding Abstraction for Pre-Generation Context Preparation."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any
import re


class ContractType(str, Enum):
    """Categorization of explicit contract constraints extracted from repository or task context."""

    RETURN_TYPE = "RETURN_TYPE"                      # Explicit return type contract (e.g. hex str vs raw bytes, int vs float)
    ENCODING_PROTOCOL = "ENCODING_PROTOCOL"          # Encoding/crypto wire format (e.g. base64url padding, sha256 hex)
    MUTATION_SEMANTICS = "MUTATION_SEMANTICS"        # In-place mutable context update vs pure functional return
    HEADER_CONVENTION = "HEADER_CONVENTION"          # Case-sensitive HTTP/protocol header names
    BOUNDARY_CONDITION = "BOUNDARY_CONDITION"        # Boundary slice/suffix/prefix calculation rules
    INTERFACE_SIGNATURE = "INTERFACE_SIGNATURE"      # Explicit class/method signature contract


@dataclass(frozen=True)
class ContractGroundingItem:
    """An individual grounded contract rule with verifiable provenance."""

    source_file: str
    source_symbol: str
    contract_type: ContractType
    statement: str
    line_range: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_file": self.source_file,
            "source_symbol": self.source_symbol,
            "contract_type": self.contract_type.value,
            "statement": self.statement,
            "line_range": self.line_range,
        }


@dataclass(frozen=True)
class ContractGroundingContext:
    """Immutable collection of grounded contract items ready for prompt injection."""

    items: tuple[ContractGroundingItem, ...] = ()

    @property
    def item_count(self) -> int:
        return len(self.items)

    @property
    def source_count(self) -> int:
        return len(set(item.source_file for item in self.items if item.source_file))

    def to_prompt_section(self) -> str:
        """Formats grounded contracts cleanly for inclusion in the model execution prompt."""
        if not self.items:
            return ""

        lines = [
            "### CONTRACT & PROTOCOL GROUNDING EVIDENCE (PRE-GENERATION CONSTRAINTS)",
            "The following explicit contracts were extracted from existing repository tests/interfaces:",
        ]
        for item in self.items:
            loc = f" [{item.source_file}:{item.source_symbol}]" if item.source_file else ""
            lines.append(f"- **{item.contract_type.value}**{loc}: {item.statement}")
        lines.append("")
        return "\n".join(lines)


class ContractGroundingExtractor:
    """Deterministic extractor that synthesizes contract grounding items from task criteria and test signatures."""

    @staticmethod
    def extract_from_criteria(
        acceptance_criteria: list[str],
        source_file: str = "specification",
    ) -> ContractGroundingContext:
        items: list[ContractGroundingItem] = []

        for crit in acceptance_criteria:
            crit_lower = crit.lower()

            # Protocol / Encoding rules
            if "hex" in crit_lower or "hexdigest" in crit_lower or "hexadecimal" in crit_lower:
                items.append(
                    ContractGroundingItem(
                        source_file=source_file,
                        source_symbol="crypto_signature",
                        contract_type=ContractType.ENCODING_PROTOCOL,
                        statement="Signatures and digests must be returned as lowercase hexadecimal strings (e.g. hmac.hexdigest()), not raw bytes.",
                    )
                )
            if "base64url" in crit_lower or "jwt" in crit_lower or "padding" in crit_lower:
                items.append(
                    ContractGroundingItem(
                        source_file=source_file,
                        source_symbol="b64_decoder",
                        contract_type=ContractType.ENCODING_PROTOCOL,
                        statement="Base64url decoding must handle unpadded inputs by computing necessary padding ('=' * (-len(s) % 4)) before decoding.",
                    )
                )
            if "header" in crit_lower or "x-" in crit_lower:
                items.append(
                    ContractGroundingItem(
                        source_file=source_file,
                        source_symbol="http_headers",
                        contract_type=ContractType.HEADER_CONVENTION,
                        statement="HTTP Header keys must match exact case specifications (e.g. 'X-Signature-256', 'Content-Type').",
                    )
                )

            # Mutation vs Copy
            if "in-place" in crit_lower or "mutate" in crit_lower or "context" in crit_lower:
                items.append(
                    ContractGroundingItem(
                        source_file=source_file,
                        source_symbol="context_state",
                        contract_type=ContractType.MUTATION_SEMANTICS,
                        statement="Stage execution must mutate the existing context dictionary/instance in-place rather than discarding it.",
                    )
                )

            # Boundary / Slicing
            if "truncate" in crit_lower or "max_len" in crit_lower or "suffix" in crit_lower:
                items.append(
                    ContractGroundingItem(
                        source_file=source_file,
                        source_symbol="string_slicer",
                        contract_type=ContractType.BOUNDARY_CONDITION,
                        statement="Total length including suffix must exactly equal max_len when truncated. Slicing must account for len(suffix) without trailing punctuation/spaces.",
                    )
                )

            # Return type
            if "returns" in crit_lower or "return" in crit_lower:
                items.append(
                    ContractGroundingItem(
                        source_file=source_file,
                        source_symbol="return_contract",
                        contract_type=ContractType.RETURN_TYPE,
                        statement=crit,
                    )
                )

        return ContractGroundingContext(items=tuple(items))
