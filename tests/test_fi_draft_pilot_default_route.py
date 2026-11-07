"""The 2000/1021 -> 1995/283 draft pilot stays off the default route.

The pilot (third isolated apply, local namespace head swap, main-fold
publication) is armed only by caller-supplied draft inputs.  Default amendment
processing supplies none, so it must never reach a pilot execution entry.
"""

import copy

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.finland.corpus import get_corpus_store
from lawvm.finland.fi_substitutions_occurrence import (
    FI_DRAFT_AMENDING_WORK_ID,
    FI_DRAFT_TARGET_WORK_ID,
)
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.statute import ReplayState, StatuteContext

_FINLEX_ARCHIVE = resolve_farchive_path("finlex.farchive")[0]


@pytest.mark.skipif(
    not _FINLEX_ARCHIVE.exists(),
    reason="data/finlex.farchive not present; skipping real-corpus test",
)
def test_default_process_of_the_pilot_pair_never_enters_the_pilot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.fi_local_execution_admission as admission

    def refuse(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("default processing entered the FI draft pilot")

    for name in (
        "try_admit_fi_draft_transition",
        "try_admit_and_commit_fi_draft_transition",
        "prepare_fi_draft_main_fold_publication",
        "build_fi_draft_main_fold_publication_receipt",
    ):
        monkeypatch.setattr(admission, name, refuse)

    store = get_corpus_store()
    parent_xml = store.read_source(FI_DRAFT_TARGET_WORK_ID)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=FI_DRAFT_AMENDING_WORK_ID,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id=FI_DRAFT_TARGET_WORK_ID,
            corpus=store,
        ),
        ProcessAmendmentSinks(),
    )

    # Processing completed on the default shape with every pilot entry
    # replaced by a refusing stub, so none was reached.
    assert result.output.ir.children
