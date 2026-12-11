"The shared assessment import graph must not require a consumer/vendor-specific module.\n\nWhatever the exporter drops, the SURVIVING\nshared code must still import, and the producer must still emit its bundle: a shared module may\nnot route its reason vocabulary through an excluded module.\n\nThe check runs in a fresh interpreter with a meta-path blocker that mirrors the export filter by\nmodule FILE NAME, so the assertion is about the import graph the exporter would see — not about\nthis worktree's file list. The blocker is fire-drilled on a synthetic module first, so a blocker\nthat silently matched nothing could not pass this test.\n"

import os
import re
import subprocess
import sys
import textwrap

import pytest

from lawvm.finland import assessment_bundle_wire as wire
from lawvm.finland.he_disposition_adapter import HEAssessmentInputs, assess_he_operations
from lawvm.finland.statute_disposition_adapter import StatuteAssessmentInputs, assess_statute_sections

_FILTERED_IMPORT_PROBE = textwrap.dedent(
    """
    import importlib
    import importlib.abc
    import pathlib
    import sys

    src_root = pathlib.Path(sys.argv[1]).resolve()
    BLOCKED_STEM = "private_bridge"

    class ExportFilter(importlib.abc.MetaPathFinder):
        \"\"\"Model the export filter: any module whose name names the excluded owner is absent.\"\"\"

        def find_spec(self, fullname, path=None, target=None):
            if BLOCKED_STEM in fullname.rsplit(".", 1)[-1]:
                raise ImportError(
                    f"{fullname} is not exported (module name names {BLOCKED_STEM!r})"
                )
            return None

    sys.meta_path.insert(0, ExportFilter())

    # Fire drill: the synthetic module IS blocked, its neutral twin is not.
    try:
        importlib.import_module("vendor_private_bridge_marker")
    except ImportError as exc:
        assert "is not exported" in str(exc), exc
    else:  # pragma: no cover - the blocker must fire
        raise AssertionError("export filter did not fire on a vendor-named module")
    importlib.import_module("neutral_marker")

    # The shared assessment graph, the CLI and the Finnish tool modules must all import.
    import lawvm
    assert pathlib.Path(lawvm.__file__).resolve() == src_root / "lawvm/__init__.py"
    import lawvm.core.assessment_bundle
    import lawvm.core.projection_loss
    import lawvm.finland.assessment_reason_projection
    import lawvm.finland.he_disposition_adapter
    import lawvm.finland.statute_disposition_adapter
    import lawvm.tools.fi_appendix_structure
    import lawvm.tools.fi_he_assessment_bundle
    import lawvm.tools.fi_he_ir_compare
    import lawvm.tools.fi_he_op_census
    import lawvm.tools.fi_he_rx_audit_packet
    import lawvm.tools.fi_statute_ir_census

    sys.argv = ["lawvm", "--help"]
    from lawvm.runtime_frame_reserve import cli_main

    try:
        cli_main()
    except SystemExit as exc:  # argparse exits after printing help
        assert exc.code in (0, None), exc.code

    # A representative assessment producer emits its bundle in the same filtered interpreter.
    from lawvm.finland.he_disposition_adapter import HEAssessmentInputs, assess_he_operations

    SEC = "\\u00a7"
    BODY = "Viidennen pykalan uusi teksti riittavan pitkana vertailua varten."
    CLAUSE = f"Eduskunnan paatoksen mukaisesti muutetaan testilain (123/2020) 5 {SEC} seuraavasti:"
    xml = (
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><act><mainBody>'
        '<hcontainer name="bills"><hcontainer name="bill" eId="bill_1">'
        f'<hcontainer name="enactingClause"><p>{CLAUSE}</p></hcontainer>'
        f'<hcontainer name="statuteProvisionsWrapper">'
        f'<section eId="bill_1__sec_5"><p>5 {SEC} {BODY}</p></section>'
        "</hcontainer></hcontainer></hcontainer></mainBody></act></akomaNtoso>"
    ).encode()
    # A source-only op: the reference never proposes section 9, so this unit escalates to a reason
    # the consumer vocabulary can only state by collapsing it (a receipted projection).
    reading = (
        f"{CLAUSE}\\n5 {SEC} {BODY}\\n"
        f"Muutetaan testilain (123/2020) 9 {SEC} seuraavasti:\\n9 {SEC} {BODY}\\n"
    )
    report = assess_he_operations(
        HEAssessmentInputs(xml_bytes=xml, reading_text=reading, he_year=2020, he_number=1)
    )
    reasons = sorted(
        row["disposition"].get("reason", "") for row in report.bundle["disposition_ledger"]
    )
    assert "no_verifying_evidence" in reasons, reasons
    assert report.canonical_json()
    for name, module in tuple(sys.modules.items()):
        if name == "lawvm" or name.startswith("lawvm."):
            path = getattr(module, "__file__", None)
            if path is not None:
                assert pathlib.Path(path).resolve().is_relative_to(src_root / "lawvm"), (name, path)
    print("FILTERED_IMPORT_OK")
    """
)


def _src_root() -> str:
    # Honest control hook: point the probe at another source tree (e.g. a pre-change export copy)
    # to show that this guard fails on the import graph it is meant to exclude.
    override = os.environ.get("LAWVM_ASSESSMENT_EXPORT_PROBE_SRC")
    if override:
        return override
    import lawvm

    return str(os.path.dirname(os.path.dirname(os.path.abspath(lawvm.__file__))))


def test_shared_assessment_imports_and_emits_without_a_vendor_named_module(tmp_path) -> None:
    (tmp_path / "vendor_private_bridge_marker.py").write_text("MARKER = 'vendor'\n", encoding="utf-8")
    (tmp_path / "neutral_marker.py").write_text("MARKER = 'neutral'\n", encoding="utf-8")

    env = dict(os.environ)
    src_root = _src_root()
    env["PYTHONPATH"] = os.pathsep.join([str(tmp_path), src_root])
    env["PYTHONNOUSERSITE"] = "1"

    completed = subprocess.run(
        [sys.executable, "-P", "-c", _FILTERED_IMPORT_PROBE, src_root],
        capture_output=True,
        text=True,
        env=env,
        timeout=300,
    )
    assert completed.returncode == 0, (
        f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    )
    assert "FILTERED_IMPORT_OK" in completed.stdout


@pytest.mark.parametrize("producer", ["he", "statute"])
def test_assessment_producer_rejects_mislabeled_bundle(
    producer: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Corrupt only the record presented for validation. Both production routes
    # must refuse it rather than treating incoming metadata as the expected ID.
    build = wire.build_assessment_bundle

    def mislabel(*args, **kwargs):
        return {**build(*args, **kwargs), "schema_id": "invalid.assessment_bundle/v1"}

    monkeypatch.setattr(wire, "build_assessment_bundle", mislabel)
    with pytest.raises(wire.AssessmentBundleShapeError, match=rf"^schema_id must be {re.escape(repr(wire.SCHEMA_ID))}$"):
        if producer == "he":
            assess_he_operations(HEAssessmentInputs(
                xml_bytes=b"<akomaNtoso/>", reading_text="", he_year=2020, he_number=1,
            ))
        else:
            assess_statute_sections(StatuteAssessmentInputs(
                xml_bytes=b"<statute><body/></statute>", reading_text="", year=2099, number=1,
            ))
