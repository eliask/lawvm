"""Legal as-of entry points accept only an exact real YYYY-MM-DD spelling.

Basic dates, week dates, impossible dates, and surrounding whitespace are
refused. They are not parsed and then rewritten.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from lawvm.tools import cli, provenance, read_provision, reconcile

_VALID = "2026-01-01"
_REFUSED = ("20260101", "2026-W01-4", "2026-02-31", " 2026-01-01 ")


def test_calendar_entry_points_keep_exact_canonical_spelling() -> None:
    assert reconcile._calendar_as_of(_VALID) == _VALID
    assert provenance._calendar_as_of(_VALID) == _VALID
    assert read_provision._require_explicit_as_of(SimpleNamespace(as_of=_VALID)) == _VALID
    cli._require_explicit_legal_as_of(SimpleNamespace(as_of=_VALID), command="reconcile")


@pytest.mark.parametrize("as_of", _REFUSED)
def test_calendar_entry_points_refuse_noncanonical_spellings(
    as_of: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(ValueError, match="LAWVM_AS_OF_INVALID") as reconcile_exc:
        reconcile._calendar_as_of(as_of)
    with pytest.raises(ValueError, match="LAWVM_AS_OF_INVALID") as provenance_exc:
        provenance._calendar_as_of(as_of)
    with pytest.raises(SystemExit) as read_exc:
        read_provision._require_explicit_as_of(SimpleNamespace(as_of=as_of))
    with pytest.raises(SystemExit) as cli_exc:
        cli._require_explicit_legal_as_of(SimpleNamespace(as_of=as_of), command="provenance")

    assert read_exc.value.code == 2
    assert cli_exc.value.code == 2
    err = capsys.readouterr().err
    assert err.count("LAWVM_AS_OF_INVALID") == 2
    for message in (str(reconcile_exc.value), str(provenance_exc.value), err):
        assert repr(as_of) in message
        assert "LAWVM_AS_OF_REQUIRED" not in message
    if as_of != " 2026-01-01 ":
        assert _VALID not in str(reconcile_exc.value)
        assert _VALID not in str(provenance_exc.value)
        assert _VALID not in err


def test_omitted_as_of_stays_required_not_invalid() -> None:
    with pytest.raises(ValueError, match="LAWVM_AS_OF_REQUIRED") as reconcile_exc:
        reconcile._calendar_as_of("")
    with pytest.raises(ValueError, match="LAWVM_AS_OF_REQUIRED") as provenance_exc:
        provenance._calendar_as_of("")
    assert "LAWVM_AS_OF_INVALID" not in str(reconcile_exc.value)
    assert "LAWVM_AS_OF_INVALID" not in str(provenance_exc.value)
    with pytest.raises(SystemExit) as read_exc:
        read_provision._require_explicit_as_of(SimpleNamespace(as_of=""))
    assert read_exc.value.code == 2
