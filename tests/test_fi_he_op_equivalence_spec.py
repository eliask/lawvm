"""``HEOpEquivalenceSpec`` — the DECLARED, content-addressed equivalence descriptor (P3.2).

Hermetic. Proves the spec is deterministic + content-addressed, that a change to the rule set /
parser behaviour version / a fold implementation RE-KEYS the ``spec_id``, and that the spec's
composed ``equivalence_id`` reproduces the one ``compare_he``'s ReferenceExact / payload
disposition path is proven under (so the spec is a faithful DESCRIPTION, not a new equivalence).
"""
from __future__ import annotations

from lawvm.core.op_equivalence import EncodingFold
from lawvm.tools.fi_he_ir_compare import (
    FI_HE_PAYLOAD_EQUIVALENCE_ID,
    FOLD_SET_FINGERPRINT,
    HE_OP_EQUIVALENCE_SPEC,
    PARSER_ID,
    _canon_ordinal_homograph_key,
)
from lawvm.tools.fi_he_op_equivalence_spec import (
    HEOpEquivalenceSpec,
    _compute_spec_id,
    build_he_op_equivalence_spec,
    declared_rules,
)


def _build() -> HEOpEquivalenceSpec:
    return build_he_op_equivalence_spec(
        parser_id=PARSER_ID,
        fold_set_fingerprint=FOLD_SET_FINGERPRINT,
        matching_key_normalizer=_canon_ordinal_homograph_key,
    )


def test_spec_is_deterministic() -> None:
    # Same inputs → byte-identical spec (content-addressed, no clock/random).
    a, b = _build(), _build()
    assert a == b
    assert a.spec_id == b.spec_id == HE_OP_EQUIVALENCE_SPEC.spec_id
    assert a.spec_id.startswith("heopeq:")


def test_spec_equivalence_id_reproduces_compare_he_equivalence() -> None:
    # The spec DESCRIBES the equivalence compare_he already applies — its composed id must be the
    # SAME string a payload ReferenceExact / Corroborated is proven under (byte-identical), so the
    # spec adds identity WITHOUT introducing a second, divergent equivalence.
    assert HE_OP_EQUIVALENCE_SPEC.equivalence_id == FI_HE_PAYLOAD_EQUIVALENCE_ID


def test_declared_rules_cover_every_fold_plus_matching_key() -> None:
    # The declared rule set is exactly: one rule per inert payload fold (EncodingFold), in
    # declaration order, then the single matching-key ordinal-homograph rule.
    rules = declared_rules()
    fold_rules = [r for r in rules if r.layer == "payload_inert_fold"]
    key_rules = [r for r in rules if r.layer == "matching_key"]
    assert [r.rule_id for r in fold_rules] == [f.value for f in EncodingFold]
    assert [r.rule_id for r in key_rules] == ["ordinal_glyph_homograph"]
    # closed: every rule is on one of the two declared symmetric layers
    assert {r.layer for r in rules} == {"payload_inert_fold", "matching_key"}


def test_spec_id_rekeys_on_rule_set_change() -> None:
    # Dropping a declared rule id RE-KEYS the spec_id (the rule set is part of the content
    # address) — a silently-shrunk equivalence cannot keep the old id.
    spec = HE_OP_EQUIVALENCE_SPEC
    full = spec.spec_id
    shrunk = _compute_spec_id(
        rule_ids=spec.rule_ids[:-1],  # drop the matching-key rule
        behavior_fingerprint=spec.behavior_fingerprint,
        parser_id=spec.parser_id,
        fold_set_fingerprint=spec.fold_set_fingerprint,
        unicode_deps=spec.unicode_deps,
    )
    assert shrunk != full


def test_spec_id_rekeys_on_parser_behavior_version() -> None:
    # A parser BEHAVIOR bump (the @bN suffix of PARSER_ID) re-keys — the shared-parser caveat is
    # version-scoped, so a changed parser cannot inherit the old spec identity.
    spec = HE_OP_EQUIVALENCE_SPEC
    bumped = _compute_spec_id(
        rule_ids=spec.rule_ids,
        behavior_fingerprint=spec.behavior_fingerprint,
        parser_id="lawvm.finland.he_branch_parser._parse_one_clause@b2",
        fold_set_fingerprint=spec.fold_set_fingerprint,
        unicode_deps=spec.unicode_deps,
    )
    assert bumped != spec.spec_id


def test_spec_id_rekeys_on_fold_or_behavior_or_unicode_change() -> None:
    # Each remaining content-address input independently re-keys: a changed fold-set fingerprint,
    # a changed behaviour fingerprint (a silent fold-implementation edit), and a changed unicode
    # dependency set.
    spec = HE_OP_EQUIVALENCE_SPEC
    base = spec.spec_id
    assert base != _compute_spec_id(
        rule_ids=spec.rule_ids,
        behavior_fingerprint=spec.behavior_fingerprint,
        parser_id=spec.parser_id,
        fold_set_fingerprint="deadbeefdeadbeef",
        unicode_deps=spec.unicode_deps,
    )
    assert base != _compute_spec_id(
        rule_ids=spec.rule_ids,
        behavior_fingerprint="0000000000000000",
        parser_id=spec.parser_id,
        fold_set_fingerprint=spec.fold_set_fingerprint,
        unicode_deps=spec.unicode_deps,
    )
    assert base != _compute_spec_id(
        rule_ids=spec.rule_ids,
        behavior_fingerprint=spec.behavior_fingerprint,
        parser_id=spec.parser_id,
        fold_set_fingerprint=spec.fold_set_fingerprint,
        unicode_deps=("cf:changed", "zs:changed"),
    )


def test_behavior_fingerprint_captures_matching_key_behavior() -> None:
    # Injecting the matching-key normaliser changes the behaviour fingerprint vs omitting it —
    # proof the ordinal-homograph fold's OUTPUTS are actually folded into the fingerprint (so a
    # change to that fold re-keys the spec).
    with_key = build_he_op_equivalence_spec(
        parser_id=PARSER_ID,
        fold_set_fingerprint=FOLD_SET_FINGERPRINT,
        matching_key_normalizer=_canon_ordinal_homograph_key,
    )
    without_key = build_he_op_equivalence_spec(
        parser_id=PARSER_ID,
        fold_set_fingerprint=FOLD_SET_FINGERPRINT,
        matching_key_normalizer=None,
    )
    assert with_key.behavior_fingerprint != without_key.behavior_fingerprint
