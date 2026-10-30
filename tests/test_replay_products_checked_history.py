"""FI replay/runtime/cache preserve-or-refuse for explicit checked history.

PRIMARY BOUNDARY. Default compile stays empty and cache keys stay
``release|engine`` / historical PIT selectors. An explicit
``checked_transition_history_input`` is forwarded through
``build_replay_products`` and rematerialize/cache either preserve the
compile-produced influence or refuse. Equal timelines with different
required-effect influence must not become the same clean result. Not
serving, not default-route activation, not a public CLI/HTTP field.
"""

import pytest

from lawvm.api.service import pit_materialization_cache_key, provision_runtime_cache_key
from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline import materialize_pit_ex
from lawvm.finland.replay_products import build_replay_products
from lawvm.finland.replay_request import ReplayXmlRequest
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.provision_state import ProvisionStateRuntime
from tests.test_timeline_history_input_account import (
    _AFFECTED,
    _account,
    _unresolved,
)


def _ctx(*, statute_id: str = _AFFECTED) -> StatuteContext:
    return StatuteContext(
        id=statute_id,
        title="Checked history replay products",
        base_ir=IRNode(kind=IRNodeKind.BODY),
        base_xml_bytes=b"<body/>",
    )


def _influence_account():
    return _account((_unresolved(),), ())


def _products(**kwargs):
    ctx = kwargs.pop("ctx", None) or _ctx()
    return build_replay_products(
        ctx=ctx,
        statute_id=ctx.id,
        replay_fold_state=ReplayState(ir=ctx.base_ir),
        lo_ops_out=[],
        as_of="2026-01-26",
        **kwargs,
    )


def test_default_replay_products_compile_stays_empty() -> None:
    products = _products()
    assert products.required_effect_influence_account is None
    assert products.timelines is not None
    pit = materialize_pit_ex(
        products.timelines,
        "2026-01-26",
        base=IRStatute(statute_id=_AFFECTED, title="t", body=products.replay_fold_state.ir),
        admission_context=products.absence_admission_context,
    )
    assert pit.materialization_status == "materialized"
    assert all(issue.kind != "required_effect_influence_active" for issue in pit.issues)


def test_explicit_account_reaches_products_and_degrades_first_pit() -> None:
    account = _influence_account()
    products = _products(checked_transition_history_input=account)
    influence = products.required_effect_influence_account
    assert influence is account.influence_account
    assert influence is not None
    assert influence.influence_count > 0
    base = IRStatute(statute_id=_AFFECTED, title="t", body=products.replay_fold_state.ir)
    assert products.timelines is not None
    clean = materialize_pit_ex(
        products.timelines,
        "2026-01-26",
        base=base,
        admission_context=products.absence_admission_context,
    )
    degraded = materialize_pit_ex(
        products.timelines,
        "2026-01-26",
        base=base,
        admission_context=products.absence_admission_context,
        required_effect_influence_account=influence,
    )
    assert clean.materialization_status == "materialized"
    assert degraded.materialization_status == "degraded_timeline_issues"
    assert any(issue.kind == "required_effect_influence_active" for issue in degraded.issues)
    assert clean.statute.body == degraded.statute.body


def test_preview_cache_is_not_shared_with_explicit_account() -> None:
    cache: dict[object, object] = {}
    default = _products(fold_backfill_preview_cache=cache)
    accounted = _products(
        fold_backfill_preview_cache=cache,
        checked_transition_history_input=_influence_account(),
    )
    assert default.required_effect_influence_account is None
    assert accounted.required_effect_influence_account is not None
    assert accounted.required_effect_influence_account.influence_count > 0


def test_preview_timelines_plus_explicit_account_refuse() -> None:
    with pytest.raises(ValueError, match="preview timelines"):
        _products(
            fold_backfill_preview_raw_timelines={},
            checked_transition_history_input=_influence_account(),
        )


def test_runtime_cache_key_unchanged_without_influence() -> None:
    assert provision_runtime_cache_key("rel", "2023/127") == "rel|2023/127"
    assert provision_runtime_cache_key("rel", "2023/127", influence_account_root="abc") == "rel|2023/127|influence:abc"


def test_pit_cache_key_unchanged_without_influence() -> None:
    default = pit_materialization_cache_key(
        release_id="rel",
        jurisdiction="fi",
        language="fi",
        engine="2023/127",
        as_of="2026-01-26",
        query_type="governing",
        territory=None,
    )
    assert default == "rel|fi|fi|2023/127|2026-01-26|governing|\x1fomitted"
    influenced = pit_materialization_cache_key(
        release_id="rel",
        jurisdiction="fi",
        language="fi",
        engine="2023/127",
        as_of="2026-01-26",
        query_type="governing",
        territory=None,
        influence_account_root="abc",
    )
    assert influenced == default + "|influence:abc"
    assert influenced != default


def test_provision_runtime_stores_influence_without_public_field() -> None:
    account = _influence_account()
    runtime = ProvisionStateRuntime(
        statute_id=_AFFECTED,
        title="t",
        timelines={},
        migration_events=(),
        absence_admission_context=None,
        base=IRStatute(statute_id=_AFFECTED, title="t", body=IRNode(kind=IRNodeKind.BODY)),
        timeline_breaks=(),
        temporal_schedule_deltas=(),
        findings=(),
        source_xml_provider=lambda _sid: None,
        required_effect_influence_account=account.influence_account,
    )
    assert runtime.required_effect_influence_account is account.influence_account
    payload = runtime.resolve(provision="section:1", as_of="2026-01-26")
    assert "required_effect_influence_account" not in payload
    assert payload.get("schema") == "lawvm.provision_state.v1"


def test_replay_xml_request_defaults_to_empty_account() -> None:
    request = ReplayXmlRequest(parent_id=_AFFECTED)
    assert request.checked_transition_history_input is None
