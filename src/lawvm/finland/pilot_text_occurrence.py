"""FI source-plane pilot occurrence for amendment ``2000/1021``.

The source occurrence is the exact ``block[@name='substitutions']`` instruction
container inside the enacting formula.  It is not a parsed operation: one such
container may later yield zero, one, or many candidates.  This module inventories
the structural selector and every excluded sibling/outside-text fragment before
building an inert text-scope account over the pinned pilot bytes.

Evidence only.  The result never closes the D2 candidate population and never
authorizes replay, mutation, permits, publication, or reliance.
"""

import hashlib
from dataclasses import dataclass, field
from typing import ClassVar, TypeAlias, cast

from lxml import etree

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.source_acquisition import SourceBundleAdmission
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.core.promotion_chain_carriers.hashing import JsonValue, content_address, is_content_hash
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
from lawvm.core.text_instruction_scope import (
    DeclaredTextInstructionPopulation,
    ObservedTextInstructionPopulation,
    SourceUnitCharSpan,
    TextInstructionOccurrenceSourceBinding,
    TextInstructionScopeError,
    TextInstructionScopeValidation,
    TextSourceInstructionOccurrence,
    canonical_text_hash,
    validate_text_instruction_scope,
)
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.transparent_store import (
    FiStagedSourceBindingInvalid,
    validate_fi_staged_source_binding,
)
from lawvm.finland.pilot_validation_traversal import deduplicate_nested_validation
from lawvm.substrate.canonical_json import nfc
from lawvm.substrate.source import (
    Availability,
    Locator,
    LogicalKind,
    SourceBundleVersion,
    SourceLocatorRef,
    SourceManifestation,
    SourcePolicy,
    SourceRecord,
    SourceRole,
    SourceUnit,
)

FI_PILOT_AMENDING_WORK_ID = "2000/1021"
FI_PILOT_TARGET_WORK_ID = "1995/283"
FI_PILOT_TARGET_CITATION_SURFACE = "283/1995"
FI_PILOT_SOURCE_LOCATOR = "finlex://sd/2000/1021/fin/main.xml"
FI_PILOT_SOURCE_LANE = "finlex_farchive_cache"
FI_PILOT_SOURCE_LOCATOR_IDENTITY_MIGRATION_POLICY = (
    "legacy_finlex_scheme_was_process_local_observation_only;"
    "corrected_to_registered_farchive_transport_without_changing_locator_value;"
    "no_known_persisted_legacy_occurrence_population_exists_to_crosswalk"
)

FI_PILOT_XML_ROOT = "sha256:d115aafae6b2c2fe6dc9016ee124437c36e2a98ab58c8c0895b8e65e6e157dfc"
FI_PILOT_SUBSTITUTIONS_TEXT_HASH = (
    "sha256:6b526579ca0d9e7dfbe531527015cad25202b27f32f44219f0cee7e5cc097e5d"
)
FI_PILOT_SUBSTITUTIONS_TEXT_LENGTH = 227
_FI_PILOT_EXPECTED_EXTRACTION_ID = (
    "sha256:40869bf4d6348baf7c875db69cc8bc1e7362dd56fe8c5f524b66dfc490a5d380"
)

FI_PILOT_STRUCTURAL_LOCATOR = (
    "//*[local-name()='formula' and @name='enactingClause']"
    "//*[local-name()='block' and @name='substitutions']"
)
FI_PILOT_EXTRACTION_RULE_ID = "fi_xml_enacting_substitutions_descendant_text"
FI_PILOT_EXTRACTION_RULE_VERSION = "v1"
FI_PILOT_DECLARATION_RULE_ID = "fi_2000_1021_pinned_substitutions_container"
FI_PILOT_DECLARATION_RULE_VERSION = "v1"
FI_PILOT_ENUMERATION_RULE_ID = "fi_xml_enacting_substitutions_block_inventory"
FI_PILOT_ENUMERATION_RULE_VERSION = "v1"

_MAX_DIAGNOSTIC = 400
_DOMAIN_FI_SCOPE_EXCLUSION = "fi_pilot_source_scope_exclusion.v1"
_DOMAIN_FI_EXTRACTION = "fi_pilot_substitutions_container_extraction.v1"
_DOMAIN_FI_OCCURRENCE_ACCOUNT = "fi_pilot_occurrence_account.v1"
_DOMAIN_FI_SOURCE_RECORD_PROJECTION = "fi_pilot_source_record_projection.v1"
_DOMAIN_FI_MANIFESTATION_PROJECTION = "fi_pilot_manifestation_projection.v1"
_DOMAIN_FI_SOURCE_UNIT_PROJECTION = "fi_pilot_source_unit_projection.v1"
_DOMAIN_FI_SOURCE_BUNDLE_PROJECTION = "fi_pilot_source_bundle_projection.v1"
_FI_PILOT_PRESENTATION_TEXT_HASH = (
    "sha256:70e03086abecfc9f0080c7ae73bee6e28a7c704021d71acb113aefb53dc1e8df"
)

def _sha256(value: bytes) -> str:
    return f"sha256:{hashlib.sha256(value).hexdigest()}"


def _snippet(value: bytes) -> str:
    return value.decode("utf-8", errors="replace")[:_MAX_DIAGNOSTIC]


def _descendant_unicode_text(element: etree._Element) -> str:
    parts = tuple(element.itertext())
    if any(type(part) is not str for part in parts):
        raise TypeError("XML descendant text must contain exact Unicode strings")
    return "".join(cast(tuple[str, ...], parts))


@dataclass(frozen=True, slots=True)
class FiSourceScopeExclusion:
    """One source fragment explicitly outside the selected pilot container."""

    locator: str
    content_hash: str
    reason_code: str
    blocking: bool
    text_snippet: str
    exclusion_id: str = field(init=False)

    def __post_init__(self) -> None:
        for field_name in ("locator", "content_hash", "reason_code"):
            value = getattr(self, field_name)
            if type(value) is not str or not value or value != value.strip():
                raise ValueError(f"{field_name} must be exact non-empty stripped text")
        if type(self.blocking) is not bool:
            raise TypeError("blocking must be exactly bool")
        if type(self.text_snippet) is not str or len(self.text_snippet) > _MAX_DIAGNOSTIC:
            raise ValueError("text_snippet must be bounded exact text")
        if not is_content_hash(self.content_hash):
            raise ValueError("content_hash must be a sha256 content hash")
        object.__setattr__(self, "exclusion_id", self.recompute_id())

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "locator": self.locator,
            "content_hash": self.content_hash,
            "reason_code": self.reason_code,
            "blocking": self.blocking,
            "text_snippet": self.text_snippet,
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_FI_SCOPE_EXCLUSION, self._identity_body())


@dataclass(frozen=True, slots=True)
class FiSubstitutionsContainerExtraction:
    """Exact structural extraction plus all explicitly excluded formula matter."""

    source_ref: str
    raw_xml_root: str
    structural_locator: str
    canonical_text: str
    canonical_text_hash: str
    exclusions: tuple[FiSourceScopeExclusion, ...]
    extraction_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    proves_candidate_population_complete: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name in (
            "source_ref",
            "raw_xml_root",
            "structural_locator",
            "canonical_text_hash",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value:
                raise ValueError(f"{field_name} must be exact non-empty text")
        if not is_content_hash(self.raw_xml_root) or not is_content_hash(self.canonical_text_hash):
            raise ValueError("extraction roots must be sha256 content hashes")
        if type(self.canonical_text) is not str:
            raise TypeError("canonical_text must be exactly str")
        if self.canonical_text_hash != canonical_text_hash(self.canonical_text):
            raise ValueError("canonical_text_hash differs from exact canonical_text")
        if type(self.exclusions) is not tuple:
            raise TypeError("exclusions must be an exact tuple")
        fresh_exclusions: list[FiSourceScopeExclusion] = []
        for item in self.exclusions:
            if type(item) is not FiSourceScopeExclusion:
                raise TypeError("exclusions must contain exact FiSourceScopeExclusion records")
            fresh = FiSourceScopeExclusion(
                locator=item.locator,
                content_hash=item.content_hash,
                reason_code=item.reason_code,
                blocking=item.blocking,
                text_snippet=item.text_snippet,
            )
            if type(item.exclusion_id) is not str or item.exclusion_id != fresh.exclusion_id:
                raise ValueError("exclusion cached identity is stale")
            fresh_exclusions.append(fresh)
        object.__setattr__(self, "exclusions", tuple(fresh_exclusions))
        object.__setattr__(self, "extraction_id", self.recompute_id())

    def recompute_id(self) -> str:
        return content_address(
            _DOMAIN_FI_EXTRACTION,
            {
                "source_ref": self.source_ref,
                "raw_xml_root": self.raw_xml_root,
                "structural_locator": self.structural_locator,
                "canonical_text_hash": self.canonical_text_hash,
                "exclusion_ids": [item.recompute_id() for item in self.exclusions],
            },
        )

    @property
    def structurally_closed(self) -> bool:
        return not any(item.blocking for item in self.exclusions)


@dataclass(frozen=True, slots=True)
class FiPilotOccurrenceRejection:
    """Typed total failure before a source-bound occurrence can be produced."""

    code: str
    source_ref: str
    source_root: str
    message: str
    source_snippet: str

    authorizes_mutation: ClassVar[bool] = False
    proves_candidate_population_complete: ClassVar[bool] = False
    reliance_denominator_eligible: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name in ("code", "source_ref", "source_root", "message"):
            value = getattr(self, field_name)
            if type(value) is not str or not value:
                raise ValueError(f"{field_name} must be exact non-empty text")
        if type(self.source_snippet) is not str or len(self.source_snippet) > _MAX_DIAGNOSTIC:
            raise ValueError("source_snippet must be bounded exact text")


@dataclass(frozen=True, slots=True)
class FiPilotOccurrenceScope:
    """The reconstructed source graph and conservative pilot occurrence account."""

    extraction: FiSubstitutionsContainerExtraction
    source_record: SourceRecord
    manifestation: SourceManifestation
    source_unit: SourceUnit
    source_bundle_version: SourceBundleVersion
    source_witness_record: SourceWitnessRecord
    declared_population: DeclaredTextInstructionPopulation
    observed_population: ObservedTextInstructionPopulation
    binding: TextInstructionOccurrenceSourceBinding
    scope_validation: TextInstructionScopeValidation
    occurrence_account_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False
    proves_candidate_population_complete: ClassVar[bool] = False
    reliance_denominator_eligible: ClassVar[bool] = False

    def __post_init__(self) -> None:
        reconciled = _reconcile_fi_pilot_occurrence_account(self)
        object.__setattr__(self, "extraction", reconciled.extraction)
        object.__setattr__(self, "scope_validation", reconciled.scope_validation)
        object.__setattr__(self, "occurrence_account_root", reconciled.account_root)

    @deduplicate_nested_validation
    def recompute_account_root(self) -> str:
        return _reconcile_fi_pilot_occurrence_account(self).account_root

    @property
    def supplied_occurrence_account_reconciled(self) -> bool:
        """Whether this exact supplied pilot account reconciles, never D2 completeness."""

        try:
            fresh = _reconcile_fi_pilot_occurrence_account(self)
        except (TextInstructionScopeError, TypeError, ValueError):
            # Named hostile/malformed composite boundary. This convenience
            # predicate authorizes nothing; invalid graphs fail closed to False.
            return False
        return (
            self.occurrence_account_root == fresh.account_root
            and fresh.extraction.structurally_closed
            and fresh.scope_validation.supplied_populations_reconciled
        )


FiPilotOccurrenceResult: TypeAlias = FiPilotOccurrenceScope | FiPilotOccurrenceRejection


@dataclass(frozen=True, slots=True)
class _ReconciledFiPilotOccurrenceAccount:
    extraction: FiSubstitutionsContainerExtraction
    scope_validation: TextInstructionScopeValidation
    account_root: str


def _reconcile_fi_pilot_occurrence_account(
    value: FiPilotOccurrenceScope,
) -> _ReconciledFiPilotOccurrenceAccount:
    """Exact-rebuild and cross-bind every component of the inert FI account."""

    exact_fields = (
        (value.extraction, FiSubstitutionsContainerExtraction, "extraction"),
        (value.source_record, SourceRecord, "source_record"),
        (value.manifestation, SourceManifestation, "manifestation"),
        (value.source_unit, SourceUnit, "source_unit"),
        (value.source_bundle_version, SourceBundleVersion, "source_bundle_version"),
        (value.source_witness_record, SourceWitnessRecord, "source_witness_record"),
        (value.declared_population, DeclaredTextInstructionPopulation, "declared_population"),
        (value.observed_population, ObservedTextInstructionPopulation, "observed_population"),
        (value.binding, TextInstructionOccurrenceSourceBinding, "binding"),
        (value.scope_validation, TextInstructionScopeValidation, "scope_validation"),
    )
    for component, exact_type, field_name in exact_fields:
        if type(component) is not exact_type:
            raise TypeError(f"{field_name} must be exactly {exact_type.__name__}")

    fresh_extraction = FiSubstitutionsContainerExtraction(
        source_ref=value.extraction.source_ref,
        raw_xml_root=value.extraction.raw_xml_root,
        structural_locator=value.extraction.structural_locator,
        canonical_text=value.extraction.canonical_text,
        canonical_text_hash=value.extraction.canonical_text_hash,
        exclusions=value.extraction.exclusions,
    )
    if value.extraction.extraction_id != fresh_extraction.extraction_id:
        raise ValueError("extraction cached identity is stale")
    if fresh_extraction.extraction_id != _FI_PILOT_EXPECTED_EXTRACTION_ID:
        raise ValueError(
            "pilot extraction differs from the pinned complete structural inventory"
        )

    # This exact-rebuilds the complete nested witness and source-unit graph,
    # including bounded/cycle-safe JSON metadata, before any projection below.
    fresh_validation = validate_text_instruction_scope(
        source_unit=value.source_unit,
        source_bundle_version=value.source_bundle_version,
        source_witness_record=value.source_witness_record,
        declared=value.declared_population,
        observed=value.observed_population,
        bindings=(value.binding,),
    )

    # The composite stores correspondence, not merely equal-looking parallel
    # objects. A wire decoder can deliberately intern these three witness-owned
    # objects before constructing the in-memory carrier.
    if value.source_record is not value.source_witness_record.source_record:
        raise ValueError("source_record is not the witness-owned record")
    if value.manifestation is not value.source_witness_record.manifestation:
        raise ValueError("manifestation is not the witness-owned manifestation")
    if value.source_unit is not value.source_witness_record.source_unit:
        raise ValueError("source_unit is not the witness-owned source unit")
    if fresh_extraction.raw_xml_root != value.manifestation.raw_witness_hash:
        raise ValueError("extraction raw root differs from the manifestation")
    if fresh_extraction.canonical_text != value.source_unit.canonical_text:
        raise ValueError("extraction text differs from the source unit")
    if fresh_extraction.canonical_text_hash != value.source_unit.source_locator.quote_hash:
        raise ValueError("extraction text hash differs from the source locator")
    if value.binding.occurrence not in value.observed_population.occurrences:
        raise ValueError("binding occurrence is absent from the observed population")
    if (
        value.declared_population.declaration_rule_id != FI_PILOT_DECLARATION_RULE_ID
        or value.declared_population.declaration_rule_version
        != FI_PILOT_DECLARATION_RULE_VERSION
        or value.declared_population.expected_occurrence_count != 1
    ):
        raise ValueError("pilot declaration does not preserve its pinned one-occurrence profile")
    if (
        value.observed_population.enumeration_rule_id != FI_PILOT_ENUMERATION_RULE_ID
        or value.observed_population.enumeration_rule_version
        != FI_PILOT_ENUMERATION_RULE_VERSION
    ):
        raise ValueError("pilot observation does not preserve its pinned enumerator")
    if value.scope_validation.validation_id != value.scope_validation.recompute_id():
        raise ValueError("scope validation cached identity is stale")
    if value.scope_validation.validation_id != fresh_validation.validation_id:
        raise ValueError("scope validation differs from fresh composite reconciliation")

    account_root = content_address(
        _DOMAIN_FI_OCCURRENCE_ACCOUNT,
        {
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "proves_candidate_population_complete": False,
            "reliance_denominator_eligible": False,
            "extraction_id": fresh_extraction.recompute_id(),
            "source_record_projection": content_address(
                _DOMAIN_FI_SOURCE_RECORD_PROJECTION,
                value.source_record.to_canonical_dict(),
            ),
            "manifestation_projection": content_address(
                _DOMAIN_FI_MANIFESTATION_PROJECTION,
                value.manifestation.to_canonical_dict(),
            ),
            "source_unit_projection": content_address(
                _DOMAIN_FI_SOURCE_UNIT_PROJECTION,
                value.source_unit.to_canonical_dict(),
            ),
            "source_bundle_projection": content_address(
                _DOMAIN_FI_SOURCE_BUNDLE_PROJECTION,
                value.source_bundle_version.to_canonical_dict(),
            ),
            "source_witness_record_leaf_hash": value.source_witness_record.recompute_leaf_hash(),
            "declared_population_root": value.declared_population.recompute_root(),
            "observed_population_root": value.observed_population.recompute_root(),
            "binding_id": value.binding.recompute_id(),
            "scope_validation_id": fresh_validation.recompute_id(),
        },
    )
    return _ReconciledFiPilotOccurrenceAccount(
        extraction=fresh_extraction,
        scope_validation=fresh_validation,
        account_root=account_root,
    )


def _element_local_name(element: etree._Element) -> str | None:
    tag = element.tag
    if type(tag) is not str:
        return None
    return etree.QName(tag).localname


def _serialized_element_hash(element: etree._Element) -> tuple[str, str]:
    serialized = etree.tostring(element, encoding="utf-8", with_tail=False)
    return _sha256(serialized), serialized.decode("utf-8", errors="replace")[:_MAX_DIAGNOSTIC]


def _selected_structure_inventory(
    formula: etree._Element,
    selected: etree._Element,
    *,
    source_ref: str,
    source_root: str,
) -> tuple[FiSourceScopeExclusion, ...]:
    """Own selector/path attributes and any non-text selected-subtree matter."""

    rows: list[FiSourceScopeExclusion] = []
    row_index = 0

    def add(
        *,
        locator: str,
        payload: str,
        reason_code: str,
        blocking: bool,
    ) -> None:
        nonlocal row_index
        row_index += 1
        rows.append(
            FiSourceScopeExclusion(
                locator=f"{locator}/structural-matter[{row_index}]",
                content_hash=_sha256(payload.encode("utf-8")),
                reason_code=reason_code,
                blocking=blocking,
                text_snippet=payload[:_MAX_DIAGNOSTIC],
            )
        )

    nodes = (formula, *tuple(selected.iter()))
    for node_index, element in enumerate(nodes):
        local_name = _element_local_name(element)
        locator = f"enactingClause/selected-structure[{node_index}]"
        if local_name is None:
            subtree_hash, snippet = _serialized_element_hash(element)
            rows.append(
                FiSourceScopeExclusion(
                    locator=f"{locator}/non-element-node",
                    content_hash=subtree_hash,
                    reason_code="fi_unaccounted_selected_non_element_node",
                    blocking=True,
                    text_snippet=snippet,
                )
            )
            continue

        known_element = (
            element is formula
            or element is selected
            or local_name in {"i", "affectedDocument"}
        )
        if not known_element:
            add(
                locator=locator,
                payload=f"element:{local_name}",
                reason_code="fi_unaccounted_selected_element_shape",
                blocking=True,
            )

        attributes = tuple(sorted((str(key), str(value)) for key, value in element.attrib.items()))
        for attribute_name, attribute_value in attributes:
            payload = f"{local_name}@{attribute_name}={attribute_value}"
            exact_formula_selector = (
                element is formula
                and attribute_name == "name"
                and attribute_value == "enactingClause"
            )
            exact_block_selector = (
                element is selected
                and attribute_name == "name"
                and attribute_value == "substitutions"
            )
            exact_pilot_target_href = (
                source_ref == FI_PILOT_AMENDING_WORK_ID
                and source_root == FI_PILOT_XML_ROOT
                and local_name == "affectedDocument"
                and attribute_name == "href"
                and attribute_value == "/akn/fi/act/statute/1995/283"
            )
            if exact_formula_selector:
                reason = "fi_selector_owned_enacting_formula_name"
                blocking = False
            elif exact_block_selector:
                reason = "fi_selector_owned_substitutions_block_name"
                blocking = False
            elif exact_pilot_target_href:
                reason = "fi_2000_1021_target_document_href_carried_context"
                blocking = False
            else:
                reason = "fi_unaccounted_selected_attribute"
                blocking = True
            add(
                locator=locator,
                payload=payload,
                reason_code=reason,
                blocking=blocking,
            )

        if local_name == "affectedDocument" and not any(
            attribute_name == "href" for attribute_name, _ in attributes
        ):
            add(
                locator=locator,
                payload="affectedDocument@href=<missing>",
                reason_code="fi_selected_affected_document_href_missing",
                blocking=True,
            )
    return tuple(rows)


def _outside_formula_fragments(
    formula: etree._Element,
    selected: etree._Element,
    *,
    source_ref: str,
    source_root: str,
) -> tuple[FiSourceScopeExclusion, ...]:
    """Return a disjoint, total inventory of matter outside ``selected``.

    Element subtrees outside the selected path are owned as one structural row;
    text/tails on the selected path are owned separately. Unknown elements,
    comments, processing instructions, attributes, and non-whitespace text all
    block. The one benign presentation subtree is exact-source-bound to the
    pinned pilot root and quote hash.
    """

    exclusions: list[FiSourceScopeExclusion] = []
    fragment_index = 0

    def record_text(
        text: str | None,
        locator: str,
    ) -> None:
        nonlocal fragment_index
        if text is None or text == "":
            return
        fragment_index += 1
        encoded = text.encode("utf-8")
        whitespace_only = not text.strip()
        exclusions.append(
            FiSourceScopeExclusion(
                locator=f"{locator}/text-fragment[{fragment_index}]",
                content_hash=_sha256(encoded),
                reason_code=(
                    "fi_xml_formatting_whitespace_outside_instruction_container"
                    if whitespace_only
                    else "fi_unaccounted_enacting_formula_text_outside_instruction_container"
                ),
                blocking=not whitespace_only,
                text_snippet=text[:_MAX_DIAGNOSTIC],
            )
        )

    def record_subtree(element: etree._Element, locator: str) -> None:
        nonlocal fragment_index
        fragment_index += 1
        local_name = _element_local_name(element)
        subtree_hash, snippet = _serialized_element_hash(element)
        descendant_text = (
            nfc(_descendant_unicode_text(element)) if local_name is not None else ""
        )
        exact_pilot_context = (
            source_ref == FI_PILOT_AMENDING_WORK_ID
            and source_root == FI_PILOT_XML_ROOT
            and element.getparent() is formula
            and local_name == "p"
            and not element.attrib
            and len(element) == 0
            and canonical_text_hash(descendant_text) == _FI_PILOT_PRESENTATION_TEXT_HASH
        )
        if exact_pilot_context:
            reason = "fi_2000_1021_exact_enacting_presentation_context"
            blocking = False
        elif local_name == "block":
            reason = "fi_unaccounted_enacting_block_family_outside_pilot_scope"
            blocking = True
        elif local_name is None:
            reason = "fi_unaccounted_enacting_non_element_node_outside_instruction_container"
            blocking = True
        else:
            reason = "fi_unaccounted_enacting_element_outside_instruction_container"
            blocking = True
        exclusions.append(
            FiSourceScopeExclusion(
                locator=f"{locator}/subtree[{fragment_index}]",
                content_hash=subtree_hash,
                reason_code=reason,
                blocking=blocking,
                text_snippet=snippet,
            )
        )

    selected_ancestors = frozenset(selected.iterancestors())

    def visit_container(element: etree._Element, locator: str) -> None:
        record_text(element.text, locator)
        for child_index, child in enumerate(element):
            child_locator = f"{locator}/child[{child_index}]"
            if child is selected:
                pass
            elif child in selected_ancestors:
                local_name = _element_local_name(child)
                if local_name != "blockContainer" or child.attrib:
                    subtree_hash, snippet = _serialized_element_hash(child)
                    exclusions.append(
                        FiSourceScopeExclusion(
                            locator=f"{child_locator}/selected-path-wrapper",
                            content_hash=subtree_hash,
                            reason_code="fi_unaccounted_selected_path_wrapper_shape",
                            blocking=True,
                            text_snippet=snippet,
                        )
                    )
                visit_container(child, child_locator)
            else:
                record_subtree(child, child_locator)
            # A child's tail belongs to its parent, never to the child subtree.
            record_text(child.tail, locator)

    visit_container(formula, "enactingClause")
    return tuple(exclusions)


def extract_fi_substitutions_instruction_container(
    xml_bytes: bytes, *, source_ref: str
) -> FiSubstitutionsContainerExtraction | FiPilotOccurrenceRejection:
    """Extract exactly one substitutions block without parsing legal meaning."""

    if type(xml_bytes) is not bytes:
        raise TypeError("xml_bytes must be exactly bytes")
    if type(source_ref) is not str or not source_ref or source_ref != source_ref.strip():
        raise ValueError("source_ref must be exact non-empty stripped text")
    source_root = _sha256(xml_bytes)
    try:
        tree = parse_corpus_xml(xml_bytes)
    except etree.XMLSyntaxError:
        return FiPilotOccurrenceRejection(
            code="fi_pilot_source_xml_malformed",
            source_ref=source_ref,
            source_root=source_root,
            message="source XML failed the hardened non-recovering parser",
            source_snippet=_snippet(xml_bytes),
        )
    formulae = cast(
        list[etree._Element],
        tree.xpath("//*[local-name()='formula' and @name='enactingClause']"),
    )
    if len(formulae) != 1:
        return FiPilotOccurrenceRejection(
            code="fi_pilot_enacting_formula_cardinality",
            source_ref=source_ref,
            source_root=source_root,
            message=f"expected exactly one enacting formula; observed {len(formulae)}",
            source_snippet=_snippet(xml_bytes),
        )
    formula = formulae[0]
    selected = cast(
        list[etree._Element],
        formula.xpath(".//*[local-name()='block' and @name='substitutions']"),
    )
    if len(selected) != 1:
        return FiPilotOccurrenceRejection(
            code="fi_pilot_substitutions_block_cardinality",
            source_ref=source_ref,
            source_root=source_root,
            message=f"expected exactly one substitutions block; observed {len(selected)}",
            source_snippet=_snippet(xml_bytes),
        )
    block = selected[0]
    canonical_text = nfc(_descendant_unicode_text(block))
    exclusions = list(
        _selected_structure_inventory(
            formula,
            block,
            source_ref=source_ref,
            source_root=source_root,
        )
    )
    exclusions.extend(
        _outside_formula_fragments(
            formula,
            block,
            source_ref=source_ref,
            source_root=source_root,
        )
    )
    return FiSubstitutionsContainerExtraction(
        source_ref=source_ref,
        raw_xml_root=source_root,
        structural_locator=FI_PILOT_STRUCTURAL_LOCATOR,
        canonical_text=canonical_text,
        canonical_text_hash=canonical_text_hash(canonical_text),
        exclusions=tuple(exclusions),
    )


def _staged_source_binding_rejection(
    *,
    xml_bytes: bytes,
    staged_source_witness: SourceWitness | DigestWitness | None,
    source_admission: SourceBundleAdmission | None,
) -> FiPilotOccurrenceRejection | None:
    source_root = _sha256(xml_bytes)

    def reject(message: str) -> FiPilotOccurrenceRejection:
        return FiPilotOccurrenceRejection(
            code="fi_pilot_staged_source_binding_invalid",
            source_ref=FI_PILOT_AMENDING_WORK_ID,
            source_root=source_root,
            message=message,
            source_snippet=_snippet(xml_bytes),
        )

    if type(source_admission) is not SourceBundleAdmission:
        return reject(
            "pinned archival-exact pilot requires an exact source-bundle admission"
        )
    try:
        validate_fi_staged_source_binding(
            artifact_id=FI_PILOT_AMENDING_WORK_ID,
            source_bytes=xml_bytes,
            staged_source_witness=staged_source_witness,
            source_admission=source_admission,
        )
    except FiStagedSourceBindingInvalid as exc:
        return reject(str(exc))
    return None


def build_fi_2000_1021_occurrence_scope(
    xml_bytes: bytes,
    *,
    staged_source_witness: SourceWitness | DigestWitness | None,
    source_admission: SourceBundleAdmission | None,
) -> FiPilotOccurrenceResult:
    """Rebuild the pinned pilot scope from exact local source bytes."""

    if type(xml_bytes) is not bytes:
        raise TypeError("xml_bytes must be exactly bytes")
    supplied_root = _sha256(xml_bytes)
    if supplied_root != FI_PILOT_XML_ROOT:
        return FiPilotOccurrenceRejection(
            code="fi_pilot_source_root_mismatch",
            source_ref=FI_PILOT_AMENDING_WORK_ID,
            source_root=supplied_root,
            message="source bytes differ from the pinned 2000/1021 pilot manifestation",
            source_snippet=_snippet(xml_bytes),
        )
    staged_rejection = _staged_source_binding_rejection(
        xml_bytes=xml_bytes,
        staged_source_witness=staged_source_witness,
        source_admission=source_admission,
    )
    if staged_rejection is not None:
        return staged_rejection
    witness_input = cast(SourceWitness, staged_source_witness)
    admission_input = cast(SourceBundleAdmission, source_admission)
    extraction = extract_fi_substitutions_instruction_container(
        xml_bytes, source_ref=FI_PILOT_AMENDING_WORK_ID
    )
    if isinstance(extraction, FiPilotOccurrenceRejection):
        return extraction
    if (
        extraction.canonical_text_hash != FI_PILOT_SUBSTITUTIONS_TEXT_HASH
        or len(extraction.canonical_text) != FI_PILOT_SUBSTITUTIONS_TEXT_LENGTH
    ):
        return FiPilotOccurrenceRejection(
            code="fi_pilot_extracted_text_mismatch",
            source_ref=FI_PILOT_AMENDING_WORK_ID,
            source_root=extraction.raw_xml_root,
            message="extracted substitutions text differs from the pinned quote hash or length",
            source_snippet=extraction.canonical_text[:_MAX_DIAGNOSTIC],
        )

    record = SourceRecord(
        jurisdiction="fi",
        keeper=admission_input.source_lane,
        logical_kind=LogicalKind.ACT_XML,
        logical_key=FI_PILOT_AMENDING_WORK_ID,
        work_id_hint=FI_PILOT_AMENDING_WORK_ID,
    )
    manifestation = SourceManifestation(
        source_record_id=record.source_record_id,
        raw_witness_hash=extraction.raw_xml_root,
        media_type="application/xml",
        # The local archive does not expose an acquisition timestamp. Preserve
        # that fact explicitly rather than fabricating an ISO instant.
        fetched_at="not_recorded_in_local_farchive",
        locator=Locator(
            scheme="farchive",
            value=witness_input.locator,
            byte_count=len(xml_bytes),
        ),
        availability=Availability.AVAILABLE_IN_BUNDLE,
    )
    unit = SourceUnit(
        manifestation_id=manifestation.manifestation_id,
        source_record_id=record.source_record_id,
        work_id=FI_PILOT_AMENDING_WORK_ID,
        source_role=SourceRole.AMENDMENT,
        extraction_profile=(
            f"{FI_PILOT_EXTRACTION_RULE_ID}:{FI_PILOT_EXTRACTION_RULE_VERSION}"
        ),
        canonical_text=extraction.canonical_text,
        source_locator=SourceLocatorRef(
            jurisdiction="fi",
            artifact_kind="xml_structural_locator",
            source_id=extraction.structural_locator,
            quote_hash=extraction.canonical_text_hash,
            normalization_policy="xml_descendant_text_document_order_then_nfc",
            byte_span=None,
        ),
        semantic_metadata={
            "source_instruction_container": "substitutions",
            "raw_byte_span_status": "unavailable",
            "staged_source_assertion_id": admission_input.assertion_id,
            "staged_source_policy_id": admission_input.policy_id,
            "staged_source_lane": admission_input.source_lane,
        },
        normalization_facts=(
            "raw_xml_byte_span_unavailable",
            "descendant_text_concatenated_in_document_order",
            "unicode_nfc_at_source_unit_boundary",
        ),
    )
    bundle = SourceBundleVersion(
        corpus_version="fi:pilot-source-bundle:2000-1021:staged-v1",
        built_under_source_policy=SourcePolicy.ARCHIVAL_EXACT,
        checkable_under_source_policy=SourcePolicy.ARCHIVAL_EXACT,
        manifestation_ids=(manifestation.manifestation_id,),
        source_unit_ids=(unit.source_unit_id,),
        correction_event_ids=(),
    )
    lane = SourceLaneSelectionEvidence(
        rule_id="fi_pilot_staged_source_admission_binding",
        phase="acquire",
        reason="pinned pilot bytes, locator, and lane verified from the staged source read",
        selected_lane=witness_input.source_lane,
        selected_locator=witness_input.locator,
        attempts=(
            SourceLaneAttempt(
                lane=witness_input.source_lane,
                locator=witness_input.locator,
                lane_attempt_status="selected",
            ),
        ),
    )
    witness = SourceWitnessRecord(
        source_record=record,
        source_unit=unit,
        manifestation=manifestation,
        lane_selection=lane,
    )

    # Declaration is pinned by the checked-in quote root and expected length;
    # observation is reconstructed from the live structural extraction.
    declared_occurrence = TextSourceInstructionOccurrence(
        source_unit_id=unit.source_unit_id,
        span=SourceUnitCharSpan(0, FI_PILOT_SUBSTITUTIONS_TEXT_LENGTH),
    )
    observed_occurrence = TextSourceInstructionOccurrence(
        source_unit_id=unit.source_unit_id,
        span=SourceUnitCharSpan(0, len(extraction.canonical_text)),
    )
    declared = DeclaredTextInstructionPopulation(
        declaration_rule_id=FI_PILOT_DECLARATION_RULE_ID,
        declaration_rule_version=FI_PILOT_DECLARATION_RULE_VERSION,
        expected_occurrence_count=1,
        occurrences=(declared_occurrence,),
    )
    observed = ObservedTextInstructionPopulation(
        enumeration_rule_id=FI_PILOT_ENUMERATION_RULE_ID,
        enumeration_rule_version=FI_PILOT_ENUMERATION_RULE_VERSION,
        occurrences=(observed_occurrence,),
    )
    binding = TextInstructionOccurrenceSourceBinding(
        occurrence=observed_occurrence,
        source_bundle_version_id=bundle.source_bundle_version_id,
        source_witness_record_leaf_hash=witness.record_leaf_hash,
        canonical_text_hash=extraction.canonical_text_hash,
        extraction_rule_id=FI_PILOT_EXTRACTION_RULE_ID,
        extraction_rule_version=FI_PILOT_EXTRACTION_RULE_VERSION,
        enumeration_rule_id=FI_PILOT_ENUMERATION_RULE_ID,
        enumeration_rule_version=FI_PILOT_ENUMERATION_RULE_VERSION,
    )
    validation = validate_text_instruction_scope(
        source_unit=unit,
        source_bundle_version=bundle,
        source_witness_record=witness,
        declared=declared,
        observed=observed,
        bindings=(binding,),
    )
    return FiPilotOccurrenceScope(
        extraction=extraction,
        source_record=record,
        manifestation=manifestation,
        source_unit=unit,
        source_bundle_version=bundle,
        source_witness_record=witness,
        declared_population=declared,
        observed_population=observed,
        binding=binding,
        scope_validation=validation,
    )


__all__ = [
    "FI_PILOT_AMENDING_WORK_ID",
    "FI_PILOT_ENUMERATION_RULE_ID",
    "FI_PILOT_SOURCE_LANE",
    "FI_PILOT_SOURCE_LOCATOR_IDENTITY_MIGRATION_POLICY",
    "FI_PILOT_SOURCE_LOCATOR",
    "FI_PILOT_STRUCTURAL_LOCATOR",
    "FI_PILOT_SUBSTITUTIONS_TEXT_HASH",
    "FI_PILOT_TARGET_CITATION_SURFACE",
    "FI_PILOT_TARGET_WORK_ID",
    "FiPilotOccurrenceRejection",
    "FiPilotOccurrenceResult",
    "FiPilotOccurrenceScope",
    "FiSourceScopeExclusion",
    "FiSubstitutionsContainerExtraction",
    "build_fi_2000_1021_occurrence_scope",
    "extract_fi_substitutions_instruction_container",
]
