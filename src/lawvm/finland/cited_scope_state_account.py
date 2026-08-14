"""Typed observation account for the incumbent Finland cited-scope fallback.

The recursive cited-scope compiler is still the semantic owner.  This carrier
records the exact source, live-state, policy, operation, and requested-subject
inputs observed by one fallback call so a future incremental admission proof
can be built from facts rather than from a second parser or a cache hit.  It
contains no XML/IR object, callback, or execution authority.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, cast

from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes


CITED_SCOPE_STATE_READ_ACCOUNT_SCHEMA = "lawvm.fi.cited_scope.state_read_account.v1"
CITED_SCOPE_STATE_READ_RULE_ID = "perf.fi.cited_scope.state_read_account.v1"

StateReadDomain = Literal[
    "live_topology",
    "recursive_compiler",
    "source_bytes",
    "source_model",
    "source_parser",
    "typed_operations",
]
FallbackFamily = Literal[
    "legacy_parser",
    "parse_error",
    "parse_residual",
    "typed_recursive_compiler",
]

_DOMAINS = frozenset(
    {
        "live_topology",
        "recursive_compiler",
        "source_bytes",
        "source_model",
        "source_parser",
        "typed_operations",
    }
)
_FALLBACK_FAMILIES = frozenset(
    {"legacy_parser", "parse_error", "parse_residual", "typed_recursive_compiler"}
)


def _sha256(value: bytes) -> str:
    return f"sha256:{hashlib.sha256(value).hexdigest()}"


def _digest(value: JsonValue) -> str:
    return _sha256(canonical_json_bytes(value))


def _require_digest(name: str, value: object) -> str:
    if type(value) is not str or not value.startswith("sha256:"):
        raise ValueError(f"{name} must be a sha256: digest")
    encoded = value.removeprefix("sha256:")
    if len(encoded) != 64 or any(char not in "0123456789abcdef" for char in encoded):
        raise ValueError(f"{name} must be a lowercase sha256: digest")
    return value


def _require_text(name: str, value: object) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{name} must be non-empty text")
    return value


def _require_text_tuple(
    name: str,
    value: object,
    *,
    sorted_unique: bool = False,
) -> tuple[str, ...]:
    if type(value) is not tuple or any(type(item) is not str for item in value):
        raise ValueError(f"{name} must be a tuple of strings")
    result = tuple(cast(str, item) for item in value)
    if any(not item.strip() for item in result):
        raise ValueError(f"{name} contains blank text")
    if sorted_unique and result != tuple(sorted(set(result))):
        raise ValueError(f"{name} must be sorted and unique")
    return result


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _reject_nonfinite_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON constant is not allowed: {value!r}")


@dataclass(frozen=True, slots=True)
class CitedScopeStateReadAccount:
    """Complete root-free dependency observation for one recursive fallback."""

    parent_id: str
    cited_id: str
    source_sha256: str
    state_root: str
    topology_root: str
    parse_totality_policy_key: str
    requested_sections: tuple[str, ...]
    request_scope: Literal["all", "exact"]
    resolved_sections: tuple[str, ...]
    operation_count: int
    operation_identity_status: Literal["complete", "incomplete"]
    operation_ids: tuple[str, ...]
    operation_actions: tuple[str, ...]
    parser_lane: str
    fallback_family: FallbackFamily
    read_domains: tuple[StateReadDomain, ...]
    result_root: str
    rule_id: str = CITED_SCOPE_STATE_READ_RULE_ID
    schema: str = CITED_SCOPE_STATE_READ_ACCOUNT_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != CITED_SCOPE_STATE_READ_ACCOUNT_SCHEMA:
            raise ValueError(f"unsupported cited scope state account schema: {self.schema!r}")
        if self.rule_id != CITED_SCOPE_STATE_READ_RULE_ID:
            raise ValueError(f"unsupported cited scope state account rule: {self.rule_id!r}")
        for name in ("parent_id", "cited_id", "parse_totality_policy_key", "parser_lane"):
            _require_text(f"CitedScopeStateReadAccount.{name}", getattr(self, name))
        for name in ("source_sha256", "state_root", "topology_root", "result_root"):
            _require_digest(f"CitedScopeStateReadAccount.{name}", getattr(self, name))
        if self.request_scope not in {"all", "exact"}:
            raise ValueError("cited scope state account request_scope is invalid")
        requested = _require_text_tuple(
            "CitedScopeStateReadAccount.requested_sections", self.requested_sections
        )
        if self.request_scope == "exact" and not requested:
            raise ValueError("exact cited scope state account request requires sections")
        resolved = _require_text_tuple(
            "CitedScopeStateReadAccount.resolved_sections",
            self.resolved_sections,
            sorted_unique=True,
        )
        if any(section not in requested for section in resolved) and self.request_scope == "exact":
            raise ValueError("resolved cited scope sections exceed requested subjects")
        operation_ids = _require_text_tuple(
            "CitedScopeStateReadAccount.operation_ids", self.operation_ids
        )
        operation_actions = _require_text_tuple(
            "CitedScopeStateReadAccount.operation_actions", self.operation_actions
        )
        if type(self.operation_count) is not int or self.operation_count < 0:
            raise ValueError("cited scope operation_count must be non-negative")
        if self.operation_identity_status not in {"complete", "incomplete"}:
            raise ValueError("cited scope operation_identity_status is invalid")
        if len(operation_ids) != len(operation_actions) or len(operation_ids) > self.operation_count:
            raise ValueError("cited scope operation ids/actions must have equal length")
        if self.operation_identity_status == "complete" and len(operation_ids) != self.operation_count:
            raise ValueError("complete cited scope operation identity must cover every operation")
        if self.operation_identity_status == "incomplete" and len(operation_ids) == self.operation_count:
            raise ValueError("incomplete cited scope operation identity cannot cover every operation")
        if self.fallback_family not in _FALLBACK_FAMILIES:
            raise ValueError(f"unknown cited scope fallback family: {self.fallback_family!r}")
        if type(self.read_domains) is not tuple or not self.read_domains:
            raise ValueError("cited scope state account read_domains must be non-empty")
        domains = tuple(self.read_domains)
        if any(domain not in _DOMAINS for domain in domains):
            raise ValueError("unknown cited scope state account read domain")
        if domains != tuple(sorted(set(domains))):
            raise ValueError("cited scope state account read_domains must be sorted and unique")
        object.__setattr__(self, "requested_sections", requested)
        object.__setattr__(self, "resolved_sections", resolved)
        object.__setattr__(self, "operation_ids", operation_ids)
        object.__setattr__(self, "operation_actions", operation_actions)

    @classmethod
    def from_observation(
        cls,
        *,
        parent_id: str,
        cited_id: str,
        source_bytes: bytes,
        state_root: str,
        topology_root: str,
        parse_totality_policy_key: str,
        requested_sections: Sequence[str] | None,
        resolved_sections: Sequence[str],
        operation_count: int,
        operation_ids: Sequence[str],
        operation_actions: Sequence[str],
        parser_lane: str,
        fallback_family: FallbackFamily,
        read_domains: Sequence[StateReadDomain],
        result_scope_map: Mapping[str, tuple[str | None, str | None]],
    ) -> "CitedScopeStateReadAccount":
        if type(source_bytes) is not bytes:
            raise TypeError("cited scope state account source_bytes must be bytes")
        if not isinstance(result_scope_map, Mapping):
            raise TypeError("cited scope state account result scope must be a mapping")
        requested = tuple(str(section) for section in (requested_sections or ()))
        scope: Literal["all", "exact"] = "all" if requested_sections is None else "exact"
        canonical_result = [
            {"section": section, "scope": list(result_scope_map[section])}
            for section in sorted(result_scope_map)
        ]
        return cls(
            parent_id=parent_id,
            cited_id=cited_id,
            source_sha256=_sha256(source_bytes),
            state_root=state_root,
            topology_root=topology_root,
            parse_totality_policy_key=parse_totality_policy_key,
            requested_sections=requested,
            request_scope=scope,
            resolved_sections=tuple(sorted(set(resolved_sections))),
            operation_count=operation_count,
            operation_identity_status=(
                "complete" if len(tuple(operation_ids)) == operation_count else "incomplete"
            ),
            operation_ids=tuple(operation_ids),
            operation_actions=tuple(operation_actions),
            parser_lane=parser_lane,
            fallback_family=fallback_family,
            read_domains=tuple(sorted(set(read_domains))),
            result_root=_digest(cast(JsonValue, canonical_result)),
        )

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "rule_id": self.rule_id,
            "parent_id": self.parent_id,
            "cited_id": self.cited_id,
            "source_sha256": self.source_sha256,
            "state_root": self.state_root,
            "topology_root": self.topology_root,
            "parse_totality_policy_key": self.parse_totality_policy_key,
            "requested_sections": list(self.requested_sections),
            "request_scope": self.request_scope,
            "resolved_sections": list(self.resolved_sections),
            "operation_count": self.operation_count,
            "operation_identity_status": self.operation_identity_status,
            "operation_ids": list(self.operation_ids),
            "operation_actions": list(self.operation_actions),
            "parser_lane": self.parser_lane,
            "fallback_family": self.fallback_family,
            "read_domains": list(self.read_domains),
            "result_root": self.result_root,
        }

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.to_jsonable())

    @property
    def digest(self) -> str:
        return _sha256(self.canonical_bytes())

    @classmethod
    def from_bytes(cls, raw: bytes) -> "CitedScopeStateReadAccount":
        if type(raw) is not bytes:
            raise TypeError("CitedScopeStateReadAccount.from_bytes expects bytes")
        try:
            decoded = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_nonfinite_constant,
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("cited scope state account is not valid UTF-8 JSON") from exc
        if not isinstance(decoded, dict):
            raise ValueError("cited scope state account must be a JSON object")
        expected = {
            "schema",
            "rule_id",
            "parent_id",
            "cited_id",
            "source_sha256",
            "state_root",
            "topology_root",
            "parse_totality_policy_key",
            "requested_sections",
            "request_scope",
            "resolved_sections",
            "operation_count",
            "operation_identity_status",
            "operation_ids",
            "operation_actions",
            "parser_lane",
            "fallback_family",
            "read_domains",
            "result_root",
        }
        if set(decoded) != expected:
            raise ValueError("cited scope state account fields do not match schema")
        sequence_names = (
            "requested_sections",
            "resolved_sections",
            "operation_ids",
            "operation_actions",
            "read_domains",
        )
        for name in sequence_names:
            value = decoded[name]
            if not isinstance(value, list) or not all(type(item) is str for item in value):
                raise ValueError(f"cited scope state account {name} is malformed")
        for name in (
            "schema",
            "rule_id",
            "parent_id",
            "cited_id",
            "source_sha256",
            "state_root",
            "topology_root",
            "parse_totality_policy_key",
            "request_scope",
            "operation_identity_status",
            "parser_lane",
            "fallback_family",
            "result_root",
        ):
            if not isinstance(decoded[name], str):
                raise ValueError(f"cited scope state account {name} is malformed")
        account = cls(
            schema=decoded["schema"],
            rule_id=decoded["rule_id"],
            parent_id=decoded["parent_id"],
            cited_id=decoded["cited_id"],
            source_sha256=decoded["source_sha256"],
            state_root=decoded["state_root"],
            topology_root=decoded["topology_root"],
            parse_totality_policy_key=decoded["parse_totality_policy_key"],
            requested_sections=tuple(cast(list[str], decoded["requested_sections"])),
            request_scope=cast(Literal["all", "exact"], decoded["request_scope"]),
            resolved_sections=tuple(cast(list[str], decoded["resolved_sections"])),
            operation_count=decoded["operation_count"],
            operation_identity_status=cast(
                Literal["complete", "incomplete"], decoded["operation_identity_status"]
            ),
            operation_ids=tuple(cast(list[str], decoded["operation_ids"])),
            operation_actions=tuple(cast(list[str], decoded["operation_actions"])),
            parser_lane=decoded["parser_lane"],
            fallback_family=cast(FallbackFamily, decoded["fallback_family"]),
            read_domains=tuple(cast(list[StateReadDomain], decoded["read_domains"])),
            result_root=decoded["result_root"],
        )
        if account.canonical_bytes() != raw:
            raise ValueError("cited scope state account is not canonically encoded")
        return account


__all__ = [
    "CITED_SCOPE_STATE_READ_ACCOUNT_SCHEMA",
    "CITED_SCOPE_STATE_READ_RULE_ID",
    "CitedScopeStateReadAccount",
    "FallbackFamily",
    "StateReadDomain",
]
