#!/usr/bin/env python3
"""Split replace register into reconstruction + successor axes.

The legacy frozen-carrier disposition
(``REPLACE_SAFE`` / ``FACTORY_ONLY`` / ``NAMED_SUCCESSOR_ONLY`` /
``FORBIDDEN_SHAPE`` / ``CONSTRUCTION_ONLY``) conflated two questions:

1. Can ``dataclasses.replace`` / constructor rebuild a self-consistent value?
2. May a caller create a same-type semantic successor under an exact law?

This inventory emits **two independent axes** and defaults successor to
``NONE``. Legacy dispositions remain for continuity; they are mapped into
reconstruction only. Semantic successor permission requires an explicit entry
in ``tests/data/frozen_carrier_successor_policy_register.json`` (default empty).

Evidence only — does not authorize replay, mass-promote successors, or claim
the type-resolved call-site curtain is complete.
"""


import argparse
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

if __package__:
    from scripts.inventory_frozen_carrier_successors import (  # noqa: E402
        ClassRecord,
        scan_with_register,
    )
else:  # Direct ``python scripts/...`` execution keeps the sibling import local.
    from inventory_frozen_carrier_successors import (  # noqa: E402
        ClassRecord,
        scan_with_register,
    )

SCHEMA_ID = "lawvm.replace_register_axes_inventory"
SCHEMA_VERSION = 1
POLICY_SCHEMA_ID = "lawvm.frozen_carrier_successor_policy_register"
POLICY_SCHEMA_VERSION = 1
POLICY_REGISTER_PATH = (
    _REPO_ROOT / "tests" / "data" / "frozen_carrier_successor_policy_register.json"
)

RECONSTRUCTION_VALUES = frozenset({"SAFE", "FACTORY_REQUIRED", "SEALED_SHAPE"})
SUCCESSOR_VALUES = frozenset(
    {
        "NONE",
        "PUBLIC_EXACT_VALUE_RECONSTRUCTION",
        "OWNER_RECOMPUTE",
        "APPEND_ONLY",
        "DOMAIN_TRANSITION",
        "PROJECTION_REBUILD",
        "CHECK_THEN_SEAL",
        "PRIVATE_WORKSPACE",
    }
)

# Legacy disposition → reconstruction only. Successor is never inferred.
_LEGACY_TO_RECONSTRUCTION: Mapping[str, str] = {
    "REPLACE_SAFE": "SAFE",
    "FACTORY_ONLY": "FACTORY_REQUIRED",
    "NAMED_SUCCESSOR_ONLY": "FACTORY_REQUIRED",
    "CONSTRUCTION_ONLY": "FACTORY_REQUIRED",
    "FORBIDDEN_SHAPE": "SEALED_SHAPE",
}

@dataclass(frozen=True, slots=True)
class CarrierAxes:
    key: str
    path: str
    line: int
    legacy_disposition: str
    reconstruction: str
    successor: str
    successor_source: str  # default | policy_register
    named_successor_methods: tuple[str, ...]
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SuccessorPolicyRegister:
    schema_id: str
    schema_version: int
    successor_by_key: Mapping[str, str]
    reasons: Mapping[str, str]


def reconstruction_from_legacy(disposition: str) -> str:
    try:
        return _LEGACY_TO_RECONSTRUCTION[disposition]
    except KeyError as exc:
        raise ValueError(f"unknown legacy disposition: {disposition!r}") from exc


def load_successor_policy_register(
    path: Path | None = None,
) -> SuccessorPolicyRegister:
    register_path = path if path is not None else POLICY_REGISTER_PATH
    if not register_path.exists():
        return SuccessorPolicyRegister(
            schema_id=POLICY_SCHEMA_ID,
            schema_version=POLICY_SCHEMA_VERSION,
            successor_by_key={},
            reasons={},
        )
    raw = json.loads(register_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError(f"successor policy register must be an object: {register_path}")
    schema_id = raw.get("schema_id")
    schema_version = raw.get("schema_version")
    if schema_id != POLICY_SCHEMA_ID:
        raise ValueError(f"expected schema_id={POLICY_SCHEMA_ID!r}")
    if schema_version != POLICY_SCHEMA_VERSION:
        raise ValueError(f"expected schema_version={POLICY_SCHEMA_VERSION}")
    by_key_raw = raw.get("successor_by_key", {})
    if not isinstance(by_key_raw, dict):
        raise TypeError("successor_by_key must be an object")
    reasons_raw = raw.get("reasons", {})
    if not isinstance(reasons_raw, dict):
        raise TypeError("reasons must be an object")
    successor_by_key: dict[str, str] = {}
    for key, value in by_key_raw.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise TypeError("successor_by_key keys/values must be strings")
        if value not in SUCCESSOR_VALUES:
            raise ValueError(f"invalid successor policy {value!r} for {key}")
        if value == "NONE":
            raise ValueError(
                f"{key}: do not register NONE explicitly; omit the key (default)"
            )
        successor_by_key[key] = value
    reasons = {str(k): str(v) for k, v in reasons_raw.items()}
    missing_reason = sorted(set(successor_by_key) - set(reasons))
    if missing_reason:
        raise ValueError(
            "successor policy keys missing reasons: " + ", ".join(missing_reason)
        )
    return SuccessorPolicyRegister(
        schema_id=POLICY_SCHEMA_ID,
        schema_version=POLICY_SCHEMA_VERSION,
        successor_by_key=successor_by_key,
        reasons=reasons,
    )


def classify_axes(
    records: Sequence[ClassRecord],
    *,
    policy: SuccessorPolicyRegister | None = None,
) -> list[CarrierAxes]:
    pol = policy if policy is not None else load_successor_policy_register()
    out: list[CarrierAxes] = []
    for record in records:
        reconstruction = reconstruction_from_legacy(record.disposition)
        override = pol.successor_by_key.get(record.key)
        if override is None:
            successor = "NONE"
            source = "default"
        else:
            successor = override
            source = "policy_register"
        out.append(
            CarrierAxes(
                key=record.key,
                path=record.path,
                line=record.line,
                legacy_disposition=record.disposition,
                reconstruction=reconstruction,
                successor=successor,
                successor_source=source,
                named_successor_methods=record.named_successor_methods,
                reasons=record.reasons,
            )
        )
    return out


def build_payload(
    axes: Sequence[CarrierAxes],
    *,
    policy: SuccessorPolicyRegister,
) -> dict[str, object]:
    recon_counts = Counter(a.reconstruction for a in axes)
    succ_counts = Counter(a.successor for a in axes)
    legacy_counts = Counter(a.legacy_disposition for a in axes)
    non_none = sorted(a.key for a in axes if a.successor != "NONE")
    unknown_policy = sorted(set(policy.successor_by_key) - {a.key for a in axes})
    # Honest split: reconstruction SAFE must not be read as successor permission.
    safe_with_none = sum(
        1 for a in axes if a.reconstruction == "SAFE" and a.successor == "NONE"
    )
    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "_doc": (
            "Dual-axis replace register split. reconstruction answers mechanical "
            "rebuild safety; successor answers semantic successor permission "
            "(default NONE). Legacy REPLACE_SAFE maps to reconstruction=SAFE "
            "only — it does not mint PUBLIC_EXACT_VALUE_RECONSTRUCTION. "
            "Evidence only."
        ),
        "migration_note": (
            "Do not reuse REPLACE_SAFE / NAMED_SUCCESSOR_ONLY as the successor "
            "axis. Prefer this inventory + frozen_carrier_successor_policy_register "
            "for successor classification. The legacy disposition census remains "
            "for continuity and shape-debt banking."
        ),
        "reconstruction_counts": dict(sorted(recon_counts.items())),
        "successor_counts": dict(sorted(succ_counts.items())),
        "legacy_disposition_counts": dict(sorted(legacy_counts.items())),
        "carrier_count": len(axes),
        "successor_non_none_count": len(non_none),
        "successor_non_none_keys": non_none,
        "reconstruction_safe_with_successor_none_count": safe_with_none,
        "policy_keys_missing_from_census": unknown_policy,
        "carriers": [asdict(a) for a in axes],
    }


def scan_axes(
    *,
    repo_root: Path | None = None,
    register_path: Path | None = None,
    policy_path: Path | None = None,
) -> tuple[list[CarrierAxes], SuccessorPolicyRegister, dict[str, object]]:
    root = repo_root if repo_root is not None else _REPO_ROOT
    records, _summary, _register = scan_with_register(
        repo_root=root, register_path=register_path
    )
    policy = load_successor_policy_register(policy_path)
    axes = classify_axes(records, policy=policy)
    return axes, policy, build_payload(axes, policy=policy)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--policy-register", type=Path, default=None)
    args = parser.parse_args(argv)

    _axes, _policy, payload = scan_axes(policy_path=args.policy_register)
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0

    print(f"carriers={payload['carrier_count']}")
    print("reconstruction:")
    recon_raw = payload["reconstruction_counts"]
    assert isinstance(recon_raw, dict)
    recon_ranked: list[tuple[str, int]] = []
    for key, value in recon_raw.items():
        assert isinstance(value, int)
        recon_ranked.append((str(key), value))
    for key, count in sorted(recon_ranked, key=lambda item: (-item[1], item[0])):
        print(f"  {key}: {count}")
    print("successor:")
    succ_raw = payload["successor_counts"]
    assert isinstance(succ_raw, dict)
    succ_ranked: list[tuple[str, int]] = []
    for key, value in succ_raw.items():
        assert isinstance(value, int)
        succ_ranked.append((str(key), value))
    for key, count in sorted(succ_ranked, key=lambda item: (-item[1], item[0])):
        print(f"  {key}: {count}")
    print(
        "reconstruction_safe_with_successor_none="
        f"{payload['reconstruction_safe_with_successor_none_count']}"
    )
    print(f"successor_non_none={payload['successor_non_none_count']}")
    missing_raw = payload["policy_keys_missing_from_census"]
    assert isinstance(missing_raw, list)
    missing = [str(item) for item in missing_raw]
    if missing:
        print("policy_keys_missing_from_census:")
        for key in missing:
            print(f"  {key}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
