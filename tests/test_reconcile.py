"""Tests for the reconcile verb: replay-L1 vs oracle-L1 + divergence classes."""

from typing import Any, cast

import pytest
from lxml import etree

from lawvm.provision_state import ProvisionStateRuntime
from lawvm.tools import reconcile as rec

_FIN_NS = "http://data.finlex.fi/schema/finlex"

# A section mirroring 2011/805 §3:1: a version-pinned IN_FORCE subsection, an
# editorial note ("tulee voimaan 1.6.2026. Aiempi sanamuoto kuuluu:"), the
# superseded prior-wording subsection, a note that ADDS a momentti, and a plain
# in-force subsection.
_SECTION_XML = (
    """<section xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0" """
    f'''xmlns:finlex="{_FIN_NS}" eId="chp_3__sec_1">
      <num>1 §</num>
      <subsection finlex:originalVersion="@20260269" finlex:originalVersionLabel="17.4.2026/269">
        <content><p>AMENDED MOM1 IN FORCE</p></content>
      </subsection>
      <hcontainer finlex:outline="huomautus" name="noteAuthorial">
        <content><p>L:lla 269/2026 muutettu 1 momentti tulee voimaan 1.6.2026. Aiempi sanamuoto kuuluu:</p></content>
      </hcontainer>
      <subsection>
        <content><p>OLD MOM1 SUPERSEDED</p></content>
      </subsection>
      <hcontainer finlex:outline="huomautus" name="noteAuthorial">
        <content><p>L:lla 269/2026 lisätty 2 momentti tulee voimaan 1.6.2026.</p></content>
      </hcontainer>
      <subsection finlex:originalVersion="@20260269" finlex:originalVersionLabel="17.4.2026/269">
        <content><p>ADDED MOM2 IN FORCE</p></content>
      </subsection>
    </section>'''
).encode()

def _patch_oracle(monkeypatch, section_xml: bytes = _SECTION_XML, **meta: Any) -> None:
    el = etree.fromstring(section_xml)

    def fake_load(statute_id, section_filter, at_amendment="", lang="fin"):
        return {
            "statute_id": statute_id,
            "locator": "finlex://sd-cons/x/main.xml",
            "oracle_cutoff_date": meta.get("cutoff", "2026-04-17"),
            "oracle_version_amendment_id": meta.get("amendment", "2026/269"),
            "found": True,
            "section_el": el,
            "error": None,
        }

    monkeypatch.setattr("lawvm.tools.oracle_text.load_oracle_section", fake_load)


class TestBuildOracleL1:
    def test_keeps_in_force_drops_superseded_and_note(self, monkeypatch):
        _patch_oracle(monkeypatch)
        # as-of AFTER the 1.6.2026 commencement → 269/2026 is in force.
        l1 = rec.build_oracle_l1("2011/805", "chapter:3/section:1", "2026-06-09")
        assert l1.basis == "structural"
        assert "AMENDED MOM1 IN FORCE" in l1.text
        assert "ADDED MOM2 IN FORCE" in l1.text
        assert "SUPERSEDED" not in l1.text  # prior wording dropped
        assert "tulee voimaan" not in l1.text  # editorial note dropped
        assert "17.4.2026/269" in l1.version_markers
        # The notes whose commencement (1.6.2026) has passed are straddling.
        assert len(l1.straddling_notes) == 2

    def test_no_straddle_before_commencement(self, monkeypatch):
        _patch_oracle(monkeypatch)
        # as-of BEFORE the 1.6.2026 commencement → notes do not straddle.
        l1 = rec.build_oracle_l1("2011/805", "chapter:3/section:1", "2026-05-01")
        assert l1.straddling_notes == []


class TestReconcileClassification:
    def _patch_replay(self, monkeypatch, rendered: str, available: bool = True,
                      effective: str = "2026-04-14", src: str = "2026/222",
                      status: str | None = None):
        def fake_resolve(**kwargs):
            return {
                "statute_id": kwargs["statute_id"],
                "provision_status": status or ("selected" if available else "absent"),
                "query": {"provision": kwargs["provision"], "as_of": kwargs["as_of"],
                          "query_type": kwargs["query_type"]},
                "version": {"effective": effective, "content_state": "live"},
                "source": {"statute_id": src},
                "text": {"rendered": rendered, "available": available},
            }
        monkeypatch.setattr("lawvm.provision_state.resolve_provision_state", fake_resolve)

    def test_temporal_divergence(self, monkeypatch):
        # Replay returns the OLD wording; oracle-L1 returns the NEW in-force text
        # with straddling notes → DISAGREE (temporal). This is the live case.
        _patch_oracle(monkeypatch)
        self._patch_replay(monkeypatch, rendered="OLD MOM1 SUPERSEDED text only")
        r = rec.reconcile_provision(
            statute_id="2011/805", selector="§3:1", as_of="2026-06-09",
        )
        assert r.verdict == "DISAGREE"
        assert r.divergence_class == "temporal"
        assert r.oracle.straddling_notes

    def test_agree(self, monkeypatch):
        _patch_oracle(monkeypatch)
        # Replay returns exactly the concatenated in-force oracle text.
        self._patch_replay(
            monkeypatch,
            rendered="AMENDED MOM1 IN FORCE ADDED MOM2 IN FORCE",
        )
        r = rec.reconcile_provision(
            statute_id="2011/805", selector="§3:1", as_of="2026-06-09",
        )
        assert r.verdict == "AGREE"
        assert r.divergence_class is None
        assert r.agree_ratio >= 0.995

    def test_agree_when_replay_carries_section_heading(self, monkeypatch):
        # Replay-L1 renders "<num> § <heading> <body...>"; oracle-L1 is body-only
        # (build_temporal_spans skips num/heading). The leading heading must be
        # normalized away so the agreeing bodies are NOT reported as a divergence.
        # This is the live 2011/805 §3:1 case after the amendment-ingestion fix.
        _patch_oracle(monkeypatch)
        self._patch_replay(
            monkeypatch,
            rendered=(
                "1 § Rikoksesta tehdyn ilmoituksen kirjaaminen "
                "AMENDED MOM1 IN FORCE ADDED MOM2 IN FORCE"
            ),
            effective="2026-06-01",
            src="2026/269",
        )
        r = rec.reconcile_provision(
            statute_id="2011/805", selector="§3:1", as_of="2026-06-09",
        )
        assert r.verdict == "AGREE"
        assert r.divergence_class is None
        assert r.agree_ratio >= 0.995

    def test_editorial_divergence_no_straddle(self, monkeypatch):
        # A section with a single plain (no-marker) subsection: oracle-L1 is the
        # raw prose (basis=inline_unsegmented), no notes straddle. A text diff
        # then classifies as editorial, not temporal.
        plain_xml = (
            """<section xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0" """
            f'''xmlns:finlex="{_FIN_NS}" eId="chp_1__sec_1">
              <num>1 §</num>
              <subsection><content><p>STABLE CURRENT TEXT</p></content></subsection>
            </section>'''
        ).encode()
        _patch_oracle(monkeypatch, section_xml=plain_xml)
        self._patch_replay(monkeypatch, rendered="COMPLETELY DIFFERENT TEXT")
        r = rec.reconcile_provision(
            statute_id="2011/805", selector="§1:1", as_of="2026-05-01",
        )
        assert r.verdict == "DISAGREE"
        assert r.divergence_class == "editorial"
        assert r.oracle.straddling_notes == []

    def test_presence_divergence(self, monkeypatch):
        _patch_oracle(monkeypatch)
        self._patch_replay(monkeypatch, rendered="", available=False)
        r = rec.reconcile_provision(
            statute_id="2011/805", selector="§3:1", as_of="2026-06-09",
        )
        assert r.verdict == "DISAGREE"
        assert r.divergence_class == "presence"

    def test_straddle_but_replay_resembles_in_force_is_editorial(self, monkeypatch):
        # A straddling note exists, but replay matches the IN-FORCE text (with a
        # small typo), NOT the superseded prior wording → the diff is editorial
        # drift, not an un-applied amendment. Must NOT over-claim temporal.
        _patch_oracle(monkeypatch)
        self._patch_replay(
            monkeypatch,
            # in-force text is "AMENDED MOM1 IN FORCE ADDED MOM2 IN FORCE";
            # here replay has it with a tiny edit, far from "OLD MOM1 SUPERSEDED".
            rendered="AMENDED MOM1 IN FORCE ADDED MOM2 IN FORCEX extra",
        )
        r = rec.reconcile_provision(
            statute_id="2011/805", selector="§3:1", as_of="2026-06-09",
        )
        assert r.verdict == "DISAGREE"
        assert r.divergence_class == "editorial"


class TestSubprovisionScope:
    def test_momentti_selector_compares_at_section_scope(self, monkeypatch):
        # §3:1.2 must NOT yield a false 'presence' from the oracle being unable to
        # address a momentti; reconcile drops to section scope and flags it.
        _patch_oracle(monkeypatch)
        captured = {}

        def fake_resolve(**kwargs):
            captured.update(kwargs)
            return {
                "statute_id": kwargs["statute_id"], "provision_status": "selected",
                "query": {"provision": kwargs["provision"], "as_of": kwargs["as_of"],
                          "query_type": kwargs["query_type"]},
                "version": {"effective": "2026-04-14", "content_state": "live"},
                "source": {"statute_id": "2026/222"},
                "text": {"rendered": "AMENDED MOM1 IN FORCE ADDED MOM2 IN FORCE",
                         "available": True},
            }

        monkeypatch.setattr(
            "lawvm.provision_state.resolve_provision_state", fake_resolve
        )
        r = rec.reconcile_provision(
            statute_id="2011/805", selector="§3:1.2", as_of="2026-06-09",
        )
        # replay was resolved at SECTION scope, not the momentti
        assert captured["provision"] == "chapter:3/section:1"
        assert r.scope == "section_for_subprovision"
        assert r.scope_note is not None
        assert r.verdict != "DISAGREE" or r.divergence_class != "presence"


class TestRenderAndJson:
    def test_jsonable_shape(self, monkeypatch):
        _patch_oracle(monkeypatch)
        TestReconcileClassification()._patch_replay(
            monkeypatch, rendered="OLD MOM1 SUPERSEDED text only"
        )
        r = rec.reconcile_provision(
            statute_id="2011/805", selector="§3:1", as_of="2026-06-09",
        )
        j = rec._result_to_jsonable(r)
        assert set(j) >= {
            "selector", "locator", "verdict", "divergence_class", "agree_ratio",
            "replay", "oracle",
        }
        assert j["locator"] == "chapter:3/section:1"
        assert j["replay"]["source_amendment"] == "2026/222"
        assert j["oracle"]["basis"] == "structural"

    def test_governing_header_matches_footer(self, monkeypatch):
        _patch_oracle(monkeypatch)
        captured: dict[str, Any] = {}

        def fake_resolve(**kwargs):
            captured.update(kwargs)
            return {
                "statute_id": kwargs["statute_id"],
                "provision_status": "selected",
                "query": {
                    "provision": kwargs["provision"],
                    "as_of": kwargs["as_of"],
                    "query_type": kwargs["query_type"],
                },
                "version": {"effective": "2026-04-14", "content_state": "live"},
                "source": {"statute_id": "2026/222"},
                "text": {
                    "rendered": "AMENDED MOM1 IN FORCE ADDED MOM2 IN FORCE",
                    "available": True,
                },
            }

        monkeypatch.setattr(
            "lawvm.provision_state.resolve_provision_state", fake_resolve
        )
        r = rec.reconcile_provision(
            statute_id="2011/805",
            selector="§3:1",
            as_of="2026-06-09",
            query_type="governing",
        )
        assert captured["query_type"] == "governing"
        assert r.query_type == "governing"
        out = rec._render_human(r)
        assert "(governing @ 2026-06-09)" in out
        assert "query governing" in out
        assert "in force @" not in out

    def test_in_force_header_unchanged(self, monkeypatch):
        _patch_oracle(monkeypatch)
        TestReconcileClassification()._patch_replay(
            monkeypatch,
            rendered="AMENDED MOM1 IN FORCE ADDED MOM2 IN FORCE",
        )
        r = rec.reconcile_provision(
            statute_id="2011/805",
            selector="§3:1",
            as_of="2026-06-09",
            query_type="in_force",
        )
        out = rec._render_human(r)
        assert "(in force @ 2026-06-09)" in out
        assert "query in_force" in out
        assert "governing @" not in out

    @pytest.mark.parametrize(("status", "message"), [
        ("absent", "Replay reports the provision absent"),
        ("expired", "Replay reports an expired version"),
        ("selected", "The selected replay version has no available text."),
        ("invalid_address", "No verified replay result is available for this selector (invalid_address)."),
        ("materialization_unverified",
         "No verified replay result is available for this selector (materialization_unverified)."),
    ])
    def test_presence_governing_caption(self, monkeypatch, status, message):
        _patch_oracle(monkeypatch)
        TestReconcileClassification()._patch_replay(
            monkeypatch, rendered="", available=False, status=status
        )
        r = rec.reconcile_provision(
            statute_id="2011/805",
            selector="§3:1",
            as_of="2026-06-09",
            query_type="governing",
        )
        assert r.verdict == "DISAGREE"
        assert r.divergence_class == "presence"
        out = rec._render_human(r)
        assert "(governing @ 2026-06-09)" in out
        assert "in force @" not in out
        assert message in out
        assert "no provision in force at this selector" not in out

    def test_no_date_omits_typed_caption(self, monkeypatch):
        def boom(*_a: Any, **_k: Any) -> None:
            raise AssertionError("an empty as-of must not reach replay")

        monkeypatch.setattr("lawvm.provision_state.resolve_provision_state", boom)
        with pytest.raises(ValueError, match="LAWVM_AS_OF_REQUIRED"):
            rec.reconcile_provision(
                statute_id="2011/805",
                selector="§3:1",
                as_of="",
                query_type="in_force",
            )
        rendered = rec._render_human(
            rec.ReconcileResult(
                selector="§3:1",
                locator="chapter:3/section:1",
                statute_id="2011/805",
                as_of="",
                query_type="in_force",
                verdict="AGREE",
                divergence_class=None,
                agree_ratio=1.0,
                replay_text="body",
                replay_available=True,
                replay_version=None,
                replay_source=None,
                replay_status="selected",
                oracle=rec.OracleL1(text="body", available=True, basis="structural"),
            )
        )
        assert "in force @" not in rendered
        assert "governing @" not in rendered

    def test_unknown_query_type_is_not_false_in_force_claim(self, monkeypatch):
        _patch_oracle(monkeypatch)
        TestReconcileClassification()._patch_replay(
            monkeypatch,
            rendered="AMENDED MOM1 IN FORCE ADDED MOM2 IN FORCE",
        )
        r = rec.reconcile_provision(
            statute_id="2011/805",
            selector="§3:1",
            as_of="2026-06-09",
            query_type="not_a_real_query_type",
        )
        out = rec._render_human(r)
        assert "in force @" not in out
        assert "governing @" not in out
        assert "query not_a_real_query_type" in out

    def test_json_governing_shape_unchanged(self, monkeypatch):
        _patch_oracle(monkeypatch)
        TestReconcileClassification()._patch_replay(
            monkeypatch,
            rendered="AMENDED MOM1 IN FORCE ADDED MOM2 IN FORCE",
        )
        r = rec.reconcile_provision(
            statute_id="2011/805",
            selector="§3:1",
            as_of="2026-06-09",
            query_type="governing",
        )
        j = rec._result_to_jsonable(r)
        assert j["query_type"] == "governing"
        assert j["as_of"] == "2026-06-09"
        assert "display_selector" not in j

    def test_human_disagree_render(self, monkeypatch):
        _patch_oracle(monkeypatch)
        TestReconcileClassification()._patch_replay(
            monkeypatch, rendered="OLD MOM1 SUPERSEDED text only"
        )
        r = rec.reconcile_provision(
            statute_id="2011/805", selector="§3:1", as_of="2026-06-09",
        )
        out = rec._render_human(r)
        assert "⚠ DISAGREE (temporal)" in out
        assert "replay-L1" in out
        assert "oracle-L1" in out
        assert "DIVERGENCE is the signal" in out
        # Temporal: the "replay did NOT apply" note + cutoff context are valid.
        assert "replay did NOT apply" in out
        assert "snapshot cutoff" in out

    def test_human_agree_render_omits_stale_temporal_narratives(self, monkeypatch):
        # AGREE (replay applied the amendment): the "replay did NOT apply" note
        # and the snapshot-cutoff context line are FALSE and must not render,
        # even though straddling notes exist on the oracle side.
        _patch_oracle(monkeypatch)
        TestReconcileClassification()._patch_replay(
            monkeypatch,
            rendered="AMENDED MOM1 IN FORCE ADDED MOM2 IN FORCE",
            effective="2026-06-01",
            src="2026/269",
        )
        r = rec.reconcile_provision(
            statute_id="2011/805", selector="§3:1", as_of="2026-06-09",
        )
        assert r.verdict == "AGREE"
        assert r.oracle.straddling_notes  # straddle present on oracle side
        out = rec._render_human(r)
        assert "✔ replay and oracle agree" in out
        assert "replay did NOT apply" not in out
        assert "snapshot cutoff" not in out

    def test_human_editorial_render_omits_did_not_apply_note(self, monkeypatch):
        # DISAGREE(editorial) with a straddling note present: replay DID apply
        # the dated change (text resembles in-force, not superseded), so the
        # "replay did NOT apply" / cutoff narratives must be suppressed.
        _patch_oracle(monkeypatch)
        TestReconcileClassification()._patch_replay(
            monkeypatch,
            rendered="AMENDED MOM1 IN FORCE ADDED MOM2 IN FORCEX extra drift",
            effective="2026-06-01",
            src="2026/269",
        )
        r = rec.reconcile_provision(
            statute_id="2011/805", selector="§3:1", as_of="2026-06-09",
        )
        assert r.verdict == "DISAGREE"
        assert r.divergence_class == "editorial"
        out = rec._render_human(r)
        assert "⚠ DISAGREE (editorial)" in out
        assert "replay did NOT apply" not in out
        assert "snapshot cutoff" not in out


class _FakeProvisionRuntime:
    def __init__(self, payloads: dict[str, dict[str, Any]], statute_id: str = "2011/805") -> None:
        self.statute_id = statute_id
        self.payloads = payloads
        self.calls: list[dict[str, Any]] = []

    def resolve(
        self,
        *,
        provision: str,
        as_of: str,
        jurisdiction: str,
        query_type: str,
        territory: str | None,
        include_ir: bool,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "provision": provision,
                "as_of": as_of,
                "jurisdiction": jurisdiction,
                "query_type": query_type,
                "territory": territory,
                "include_ir": include_ir,
            }
        )
        return self.payloads[provision]


@pytest.mark.parametrize("empty_roster", [False, True])
@pytest.mark.parametrize("json_output", [False, True])
def test_whole_statute_shares_query_runtime_and_preserves_roster(
    monkeypatch, capsys, empty_roster, json_output
):
    import json
    from argparse import Namespace
    from types import SimpleNamespace

    from lawvm.core.ir import LegalAddress

    addresses = (
        LegalAddress(path=(("chapter", "3"), ("section", "1"))),
        LegalAddress(path=(("chapter", "3"), ("section", "1"), ("subsection", "1"))),
        LegalAddress(path=(("chapter", "4"), ("section", "2"))),
    )
    roster = {} if empty_roster else dict.fromkeys(addresses)
    roster_requests = []
    compiled = []
    payloads = {
        "chapter:3/section:1": {
            "provision_status": "selected",
            "version": {"effective": "2026-01-01", "content_state": "live"},
            "text": {"available": True, "rendered": "AGREED BODY"},
        },
        "chapter:4/section:2": {
            "provision_status": "materialization_unverified",
            "version": None,
            "text": {"available": False, "rendered": ""},
        },
    }

    def fake_roster(replay, *, request):
        roster_requests.append(request)
        return SimpleNamespace(timelines=roster)

    def fake_compile(*, statute_id, status_stream):
        assert statute_id == "2011/805"
        assert status_stream is not None
        runtime = _FakeProvisionRuntime(payloads)
        compiled.append(runtime)
        return runtime

    def fake_oracle(statute_id, section_filter, as_of, at_amendment=""):
        assert statute_id == "2011/805"
        assert as_of == "2026-06-09"
        assert at_amendment == ""
        return rec.OracleL1(
            text="AGREED BODY" if section_filter == "chapter:3/section:1" else "ORACLE ONLY",
            available=True,
            basis="structural",
        )

    monkeypatch.setattr("lawvm.finland.replay_request.call_replay_xml", fake_roster)
    monkeypatch.setattr("lawvm.provision_state.compile_provision_state_runtime", fake_compile)
    monkeypatch.setattr(rec, "build_oracle_l1", fake_oracle)
    rec.main(Namespace(
        statute_id="2011/805", selector="", as_of="2026-06-09",
        query_type="in_force", jurisdiction="fi", json=json_output,
    ))

    assert len(roster_requests) == 1
    assert roster_requests[0].parent_id == "2011/805"
    assert roster_requests[0].mode == "legal_pit"
    assert roster_requests[0].as_of == "2026-06-09"
    assert len(compiled) == (0 if empty_roster else 1)
    calls = [call for runtime in compiled for call in runtime.calls]
    assert [call["provision"] for call in calls] == (
        [] if empty_roster else ["chapter:3/section:1", "chapter:3/section:1", "chapter:4/section:2"]
    )
    output = capsys.readouterr().out
    if json_output:
        payload = json.loads(output)
        assert payload["checked"] == len(roster)
        assert payload["diverging_count"] == (0 if empty_roster else 1)
        if not empty_roster:
            row = payload["diverging"][0]
            assert row["selector"] == "chapter:4/section:2"
            assert row["replay"]["replay_status"] == "materialization_unverified"
            assert row["replay"]["available"] is False
    else:
        assert f"checked {len(roster)}, {0 if empty_roster else 1} diverging" in output
        assert ("chapter:4/section:2" in output) is not empty_roster


def test_reconcile_batch_compiles_once_and_matches_standalone(monkeypatch):
    selectors = ("chapter:3/section:1", "chapter:4/section:2")
    payloads = {
        selectors[0]: {
            "statute_id": "2011/805",
            "provision_status": "selected",
            "version": {"effective": "2026-04-14", "content_state": "live"},
            "source": {"statute_id": "2026/222"},
            "text": {"rendered": "FIRST BODY", "available": True},
        },
        selectors[1]: {
            "statute_id": "2011/805",
            "provision_status": "selected",
            "version": {"effective": "2026-05-01", "content_state": "live"},
            "source": {"statute_id": "2026/333"},
            "text": {"rendered": "SECOND BODY", "available": True},
        },
    }
    oracles = {
        selectors[0]: rec.OracleL1(text="FIRST BODY", available=True, basis="structural"),
        selectors[1]: rec.OracleL1(text="SECOND BODY", available=True, basis="structural"),
    }
    compiled: list[_FakeProvisionRuntime] = []

    def fake_compile(*, statute_id: str, status_stream: Any) -> _FakeProvisionRuntime:
        assert statute_id == "2011/805"
        assert status_stream is not None
        runtime = _FakeProvisionRuntime(payloads)
        compiled.append(runtime)
        return runtime

    def fake_oracle(
        statute_id: str,
        section_filter: str,
        as_of: str,
        at_amendment: str = "",
    ) -> rec.OracleL1:
        assert statute_id == "2011/805"
        assert as_of == "2026-06-09"
        return oracles[section_filter]

    def fake_resolve(**kwargs: Any) -> dict[str, Any]:
        return payloads[kwargs["provision"]]

    monkeypatch.setattr("lawvm.provision_state.compile_provision_state_runtime", fake_compile)
    monkeypatch.setattr(rec, "build_oracle_l1", fake_oracle)
    batch = rec.reconcile_provisions(
        statute_id="2011/805",
        selectors=selectors,
        as_of="2026-06-09",
    )

    assert len(compiled) == 1
    assert [call["provision"] for call in compiled[0].calls] == list(selectors)
    assert [result.replay_text for result in batch] == ["FIRST BODY", "SECOND BODY"]
    assert [result.replay_source["statute_id"] for result in batch if result.replay_source] == [
        "2026/222",
        "2026/333",
    ]

    monkeypatch.setattr("lawvm.provision_state.resolve_provision_state", fake_resolve)
    standalone = tuple(
        rec.reconcile_provision(
            statute_id="2011/805",
            selector=selector,
            as_of="2026-06-09",
        )
        for selector in selectors
    )
    assert [rec._result_to_jsonable(result) for result in batch] == [
        rec._result_to_jsonable(result) for result in standalone
    ]


def test_reconcile_batch_json_has_named_envelope_and_unchanged_results(monkeypatch):
    _patch_oracle(monkeypatch)
    TestReconcileClassification()._patch_replay(
        monkeypatch,
        rendered="AMENDED MOM1 IN FORCE ADDED MOM2 IN FORCE",
    )
    result = rec.reconcile_provision(
        statute_id="2011/805",
        selector="chapter:3/section:1",
        as_of="2026-06-09",
    )
    envelope = rec._batch_to_jsonable(
        statute_id="2011/805",
        as_of="2026-06-09",
        query_type="in_force",
        results=(result,),
    )
    assert set(envelope) == {"reconcile_batch"}
    assert envelope["reconcile_batch"]["statute_id"] == "2011/805"
    assert envelope["reconcile_batch"]["results"] == [rec._result_to_jsonable(result)]


def test_reconcile_runtime_refuses_a_different_statute_subject():
    runtime = _FakeProvisionRuntime({}, statute_id="2011/806")
    with pytest.raises(ValueError, match="LAWVM_RECONCILE_RUNTIME_SUBJECT_MISMATCH"):
        rec.reconcile_provision(
            statute_id="2011/805",
            selector="chapter:3/section:1",
            as_of="2026-06-09",
            runtime=cast(ProvisionStateRuntime, runtime),
        )


def test_reconcile_parser_accepts_repeatable_also():
    from lawvm.tools.cli import _build_parser

    args = _build_parser().parse_args(
        [
            "reconcile",
            "2011/805",
            "chapter:3/section:1",
            "--also",
            "chapter:4/section:2",
            "--also",
            "chapter:5/section:1",
            "--as-of",
            "2026-06-09",
        ]
    )
    assert args.also == ["chapter:4/section:2", "chapter:5/section:1"]


def test_reconcile_main_rejects_also_without_primary_selector(capsys):
    with pytest.raises(SystemExit, match="2"):
        rec.main(
            type(
                "Args",
                (),
                {
                    "selector": "",
                    "also": ["chapter:4/section:2"],
                    "as_of": "2026-06-09",
                    "query_type": "in_force",
                    "jurisdiction": "fi",
                    "statute_id": "2011/805",
                    "json": False,
                },
            )()
        )
    assert "--also requires a primary selector" in capsys.readouterr().err


def test_reconcile_cli_rejects_also_with_sweep(monkeypatch, capsys):
    from lawvm.tools import cli

    monkeypatch.setattr(
        "sys.argv",
        [
            "lawvm",
            "reconcile",
            "2009/1599",
            "--sweep",
            "--also",
            "chapter:6/section:26",
            "--as-of",
            "2026-11-01",
        ],
    )
    with pytest.raises(SystemExit, match="2"):
        cli._main_impl()
    assert "--also requires a selector" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("positionals", "diagnostic"),
    [
        (("2011/805",), "positional statute_id"),
        (("2011/805", "chapter:3/section:1"), "positional selector"),
    ],
)
def test_reconcile_cli_rejects_sweep_positionals(
    monkeypatch, capsys, positionals, diagnostic
):
    from lawvm.tools import cli

    monkeypatch.setattr(
        "sys.argv",
        [
            "lawvm",
            "reconcile",
            *positionals,
            "--sweep",
            "--sample",
            "1",
            "--as-of",
            "2026-11-01",
        ],
    )
    with pytest.raises(SystemExit, match="2"):
        cli._main_impl()
    assert diagnostic in capsys.readouterr().err


def test_reconcile_cli_dispatches_valid_sweep_scope(monkeypatch):
    from lawvm.tools import cli, reconcile_sweep

    captured = []
    monkeypatch.setattr(reconcile_sweep, "main", captured.append)
    monkeypatch.setattr(
        "sys.argv",
        [
            "lawvm",
            "reconcile",
            "--sweep",
            "--statute",
            "2011/805",
            "--sample",
            "1",
            "--as-of",
            "2026-11-01",
        ],
    )
    cli._main_impl()
    assert len(captured) == 1
    assert captured[0].sweep is True
    assert captured[0].statute == ["2011/805"]
    assert captured[0].sample == 1
    assert captured[0].statute_id == ""
    assert captured[0].selector == ""
