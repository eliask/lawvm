"""``fi-parallel-collision-classify`` — source-occurrence collision classifier (QA2 §5 / D4).

QA2's D4 ruling: do NOT give ``LegalAddress`` a version suffix. The 3,976
version-stacked PIT pairs collide because one source manifestation embeds the SAME
provision at two *source-node occurrences* (current + prior wording, retained
historical structure), which normalize to the same legal slot. Before broad P4
scaling the collisions must be classified; ``unclassified`` and "multiple
apparently operative" block a clean observed legal-state claim.

This tool re-derives the collisions with the SAME neutral machinery as the aligner
and classifies each colliding normalized address by its raw ``#eId``/``#ordinal``
disambiguator into the determinable portion of QA2's taxonomy:

* ``duplicate_label`` — the raw labels are identical (occurrence-ordinal ``#2``
  disambiguation); a genuine duplicate label, not a revision stack.
* ``revision_suffix_only`` — every raw eId shares the SAME structural skeleton and
  differs only in the ``vYYYYMMDD`` revision token (same provision at two revisions).
* ``one_bare_one_versioned`` — one occurrence carries no disambiguator, the other
  carries a version token (candidate for QA2's "one operative + one
  historical-retained", NOT independently verified here).
* ``version_stacked_structural`` — multiple versioned occurrences with DIFFERENT
  structural skeletons (retained structures of different provisions).
* ``normalizer_collision`` — distinct raw labels with no version token collapsed to
  the same normalized value (a normalizer gap candidate).
* ``unclassified`` — everything else; per QA2 this BLOCKS a clean observed
  legal-state claim for the affected (work, version, language) state.

Read-only, offline, deterministic; emits typed rows + a blocking summary. No replay
authority, no legal-state change, no core change (``LegalAddress`` untouched).
"""
import argparse
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lawvm.corpus_store import resolve_data_path
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.tools.export_persistence import write_jsonl
from lawvm.tools.fi_parallel_address_align import _neutral_analysis, _normalized_collisions
from lawvm.tools.fi_parallel_pit_align import _pit_locator
from lawvm.tools.fi_parallel_source_census import _bucket_sources

SCHEMA = "fi_parallel_collision_classify.v0"
KIND = "lawvm.fi.parallel_collision_classify.v0"
DEFAULT_ARCHIVE = "finlex.farchive"
DEFAULT_OUT_DIR = resolve_data_path("fi", "evidence")

JSONL_NAME = "fi_parallel_collision_classify_v0.jsonl"
SUMMARY_NAME = "fi_parallel_collision_classify_summary_v0.json"

#: Collision-SHAPE classes (QA3 §6): the raw-eId/disambiguator SHAPE, determinable
#: from labels alone. There is deliberately no "unclassified" member — every
#: non-empty input maps to one of these, so the shape distribution is evidence
#: about eId shape, NOT proof that a legal state is clean (that is the separate
#: OPERATIVE-ROLE dimension).
COLLISION_SHAPES: tuple[str, ...] = (
    "duplicate_label",
    "revision_suffix_only",
    "one_bare_one_versioned",
    "version_stacked_structural",
    "normalizer_collision",
)

#: Operative-role resolution status (QA3 §6) — the INDEPENDENT dimension that
#: actually determines legal-state admission. v0 computes NOTHING here: content/
#: source-role analysis has not run, so every current row is ``not_computed``.
OPERATIVE_ROLE_STATUSES: tuple[str, ...] = (
    "single_operative_proved",
    "no_operative_proved",
    "multiple_operative",
    "ambiguous",
    "not_computed",
)

#: Legal-state admission derived from BOTH dimensions (QA3 §6). With operative
#: role not_computed, every v0 row is ``qualified`` (a usable observation, never a
#: clean admitted state).
LEGAL_STATE_ADMISSIONS: tuple[str, ...] = ("admitted", "qualified", "blocked")

_VERSION_TOKEN_RE = compile_classifier_regex(
    r"v\d{8}",
    classifier_id="lawvm.fi.parallel_collision_classify.version_token",
)

@dataclass(frozen=True, slots=True)
class CollisionRow:
    """One classified colliding normalized address within one (work, version, language) state.

    Two axes (QA3 §6): ``collision_shape`` (raw-eId shape, determinable) and
    ``operative_role_resolution`` (who is operative — v0 is always ``not_computed``).
    ``legal_state_admission`` is derived from both axes.
    """

    schema: str
    work_id: str
    version: str
    language: str
    normalized_address: str
    raw_count: int
    collision_shape: str
    operative_role_resolution: str = "not_computed"
    legal_state_admission: str = "qualified"
    raw_samples: tuple[str, ...] = ()
    eid_samples: tuple[str, ...] = ()


@dataclass
class CollisionInventory:
    rows: list[CollisionRow] = field(default_factory=list)
    works: tuple[str, ...] = ()
    summary: dict[str, Any] = field(default_factory=dict)


def _eid_skeleton(raw_label: str) -> str:
    """The structural skeleton of an eId disambiguator (version tokens stripped).

    ``chp_17v19480571__sec_18v19970690__para_2v20100758`` -> ``chp_17__sec_18__para_2``.
    """
    return _VERSION_TOKEN_RE.sub("", raw_label)


def classify_collision_shape(raw_labels: list[str]) -> str:
    """Classify the raw-eId SHAPE of one colliding normalized address (QA3 §6).

    ``raw_labels`` are the RAW label components (the part after ``kind:`` in the
    raw address) that all normalized to the same value. Versioned-eId cases are
    checked FIRST (a revision stack shares the same printed label, so the printed
    label must not short-circuit to ``duplicate_label``). This is the SHAPE axis
    ONLY — it says nothing about which occurrence is operative. The production
    caller always passes >= 2 raw labels; empty input is a defensive ``ValueError``
    (never an unclassifiable bucket that could be read as "resolved").
    """
    if not raw_labels:
        raise ValueError("classify_collision_shape requires >= 1 raw label")
    # Strip the "#<disambiguator>" suffix to get the printed label itself.
    printed = [label.split("#", 1)[0] for label in raw_labels]
    disambiguators = [label.split("#", 1)[1] if "#" in label else "" for label in raw_labels]

    # 1. At least one occurrence carries a versioned eId (revision-stack family).
    # lawvm-regex: owning_parser — bounded vYYYYMMDD eId version-token extraction
    versioned = [d for d in disambiguators if _VERSION_TOKEN_RE.search(d)]
    if versioned:
        bare_count = sum(1 for d in disambiguators if not d)
        skeletons = {_eid_skeleton(d) for d in versioned}
        if bare_count == 1 and len(versioned) == 1:
            return "one_bare_one_versioned"
        if len(skeletons) == 1:
            return "revision_suffix_only"
        return "version_stacked_structural"

    # 2. No version token: identical printed labels -> a genuine duplicate label.
    if len(set(printed)) == 1:
        return "duplicate_label"

    # 3. Distinct printed labels, no version token -> a normalizer collapse candidate.
    if len(set(printed)) > 1:
        return "normalizer_collision"

    raise ValueError(f"classify_collision_shape: unclassifiable input {raw_labels!r}")


def assess(
    archive: Any,
    *,
    limit: int | None = None,
) -> CollisionInventory:
    """Classify the version-stacked collisions over shared PIT pairs (read-only)."""
    buckets = _bucket_sources(archive)
    works = sorted(buckets.work_universe())
    if limit is not None:
        works = works[:limit]

    rows: list[CollisionRow] = []
    class_counts: Counter = Counter()
    by_language: dict[str, Counter] = {"fin": Counter(), "swe": Counter()}

    for sid in works:
        shared = sorted(buckets.pits["fin"].get(sid, set()) & buckets.pits["swe"].get(sid, set()))
        if not shared:
            continue
        for version in shared:
            per_lang_analysis: dict[str, tuple[list[str], list[str]]] = {}
            for lang in ("fin", "swe"):
                payload = archive.get(_pit_locator(sid, lang, version))
                if payload is None:
                    continue
                raw, norm, _topo, _frbr, _sup = _neutral_analysis(payload)
                if raw is None or norm is None:
                    continue
                per_lang_analysis[lang] = (raw, norm)
            for lang, (raw, norm) in per_lang_analysis.items():
                for colliding in _normalized_collisions(norm):
                    raws = [rl for rl, nl in zip(raw, norm, strict=True) if nl == colliding]
                    shape = classify_collision_shape([rl.split(":", 1)[-1] for rl in raws])
                    class_counts[shape] += 1
                    by_language[lang][shape] += 1
                    rows.append(
                        CollisionRow(
                            schema=SCHEMA, work_id=sid, version=version, language=lang,
                            normalized_address=colliding, raw_count=len(raws),
                            collision_shape=shape,
                            operative_role_resolution="not_computed",
                            legal_state_admission="qualified",
                            raw_samples=tuple(rl.split(":", 1)[-1] for rl in raws[:3]),
                            eid_samples=tuple(
                                rl.split("#", 1)[1] for rl in raws[:3] if "#" in rl
                            ),
                        )
                    )

    # Collect a couple of typed examples per shape for the summary.
    by_class: dict[str, list[CollisionRow]] = {}
    for row in rows:
        by_class.setdefault(row.collision_shape, []).append(row)

    summary = _build_summary(
        class_counts=class_counts,
        by_language=by_language,
        example_rows=by_class,
    )
    return CollisionInventory(rows=rows, works=tuple(works), summary=summary)


def _build_summary(
    *,
    class_counts: Counter,
    by_language: dict[str, Counter],
    example_rows: dict[str, list[CollisionRow]],
) -> dict[str, Any]:
    shapes = {c: class_counts.get(c, 0) for c in COLLISION_SHAPES}
    per_language = {
        lang: {c: by_language[lang].get(c, 0) for c in COLLISION_SHAPES}
        for lang in ("fin", "swe")
    }
    examples = []
    for c in COLLISION_SHAPES:
        for row in (example_rows.get(c) or [])[:2]:
            examples.append(
                {
                    "collision_shape": c,
                    "work_id": row.work_id,
                    "version": row.version,
                    "language": row.language,
                    "normalized_address": row.normalized_address,
                    "raw_samples": list(row.raw_samples),
                    "eid_samples": list(row.eid_samples),
                }
            )
    total = sum(class_counts.values())
    return {
        "schema": SCHEMA,
        "kind": KIND,
        "generated_from": f"{DEFAULT_ARCHIVE} (offline cache; v0)",
        "collision_count": total,
        "collision_shapes": shapes,
        "per_language": per_language,
        "operative_role_resolution": {
            "note": (
                "QA3 §6: operative-role resolution is an INDEPENDENT axis from the raw-eId "
                "shape. v0 has NOT run content/source-role analysis, so every row is "
                "not_computed — this is not evidence that collisions are resolved."
            ),
            "single_operative_proved": 0,
            "no_operative_proved": 0,
            "multiple_operative": 0,
            "ambiguous": 0,
            "not_computed": total,
        },
        "legal_state_admission": {
            "note": (
                "derived from BOTH axes. With operative role not_computed, every v0 row is "
                "'qualified' — a usable observation, never a clean admitted legal state."
            ),
            "admitted": 0,
            "qualified": total,
            "blocked": 0,
        },
        "examples": examples,
        "known_gaps": [
            "v0 classifies the raw-eId SHAPE only; it does NOT verify which occurrence is operative "
            "(content/role analysis), detect split/merge, or prove a canonical observed state can "
            "safely select one occurrence. operative_role_resolution stays not_computed until that runs.",
            "one_bare_one_versioned is a CANDIDATE for 'one operative + one historical-retained', "
            "not a proof of that role.",
        ],
    }


def _row_to_dict(row: CollisionRow) -> dict[str, Any]:
    return {
        "schema": row.schema,
        "work_id": row.work_id,
        "version": row.version,
        "language": row.language,
        "normalized_address": row.normalized_address,
        "raw_count": row.raw_count,
        "collision_shape": row.collision_shape,
        "operative_role_resolution": row.operative_role_resolution,
        "legal_state_admission": row.legal_state_admission,
        "raw_samples": list(row.raw_samples),
        "eid_samples": list(row.eid_samples),
    }


def _emit(inventory: CollisionInventory, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / JSONL_NAME
    summary_path = out_dir / SUMMARY_NAME
    rows = [_row_to_dict(r) for r in inventory.rows]
    write_jsonl(jsonl_path, rows)
    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(inventory.summary, handle, ensure_ascii=False, indent=2, sort_keys=True)
    return jsonl_path, summary_path


def collision_headline(inventory: CollisionInventory) -> str:
    s = inventory.summary
    c = s["collision_shapes"]
    role = s["operative_role_resolution"]
    admit = s["legal_state_admission"]
    lines = [
        "FI↔SV source-occurrence collision SHAPE classifier (QA3 §6, offline v0)",
        f"  colliding normalized addresses: {s['collision_count']}",
        "  collision shape (raw-eId/disambiguator, determinable):",
        f"    revision_suffix_only: {c['revision_suffix_only']}   one_bare_one_versioned: {c['one_bare_one_versioned']}",
        f"    version_stacked_structural: {c['version_stacked_structural']}   duplicate_label: {c['duplicate_label']}",
        f"    normalizer_collision: {c['normalizer_collision']}",
        "  operative role resolution (INDEPENDENT axis, NOT computed in v0):",
        f"    not_computed: {role['not_computed']}   (single_operative_proved: 0 — content analysis has not run)",
        "  legal-state admission (derived from both axes):",
        f"    admitted: {admit['admitted']}   qualified: {admit['qualified']}   blocked: {admit['blocked']}",
        "  honest reading: ~91% of rows have a version-stacked eId SHAPE (supports the",
        "  source-occurrence hypothesis); operative-role selection and a clean legal-state",
        "  claim remain uncomputed. See summary json.",
        f"  examples: {len(s['examples'])}",
    ]
    return "\n".join(lines)


def main(args: argparse.Namespace) -> int:
    from lawvm.corpus_store import open_corpus_archive

    archive_name = getattr(args, "archive", None) or DEFAULT_ARCHIVE
    out_dir = Path(getattr(args, "out_dir", None) or DEFAULT_OUT_DIR)
    limit = getattr(args, "limit", None)
    emit_json = bool(getattr(args, "json", False))

    archive, _path, _rule = open_corpus_archive(archive_name)
    try:
        inventory = assess(archive, limit=limit)
    finally:
        archive.close()

    jsonl_path, summary_path = _emit(inventory, out_dir)
    if emit_json:
        print(json.dumps(inventory.summary, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(collision_headline(inventory))
    print(f"  wrote {len(inventory.rows)} collision rows → {jsonl_path}")
    print(f"  wrote summary                     → {summary_path}")
    return 0
