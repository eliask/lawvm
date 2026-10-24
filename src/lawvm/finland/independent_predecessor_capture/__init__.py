"""Independent predecessor capture — native XML base IR + static seed rows.

Internal evidence profile ``fi_native_xml_static_seed_capture_v1`` under schema
``fi.independent_predecessor_capture.internal.v1``. Collects incumbent
``StatuteContext.from_xml`` / ``_timeline_base_seed_rows`` products without
editing interpretation or genesis producers.

```
EMISSION: BANK
SERVING: NO
CHECKED_ORIGIN: NOT_MINTED
4a: NOT CLEARED
```
"""

from lawvm.finland.independent_predecessor_capture.carriers import (
    AssessedSourceHorizon,
    CaptureAccounting,
    CaptureOverallDisposition,
    CapturePhaseDisposition,
    CapturePhaseResult,
    CorrespondenceRecord,
    CorrespondenceStatus,
    FrozenInputManifest,
    HorizonAssessment,
    HorizonEvidenceKind,
    IndependentPredecessorCapture,
    InvocationRecord,
    OldBaseProduct,
    OldSeedProduct,
    SeedDateState,
    SeedProductKind,
    SourceBasisKind,
    SourceBasisRecord,
    SourceToOldAnchor,
)
from lawvm.finland.independent_predecessor_capture.constants import (
    CAPTURE_PROFILE_ID,
    CAPTURE_PROFILE_VERSION,
    CAPTURE_WORK_IDS,
    CONTROL_WORK_IDS,
    PRIMARY_WORK_ID,
    REPLICATION_WORK_ID,
    SCHEMA_ID,
)
from lawvm.finland.independent_predecessor_capture.io import (
    BANKED_DIR,
    banked_path,
    read_banked_capture,
    read_capture,
    write_capture,
)
from lawvm.finland.independent_predecessor_capture.native_xml_static_seed import (
    capture_native_xml_static_seed,
)
from lawvm.finland.independent_predecessor_capture.project import (
    capture_from_jsonable,
    capture_to_jsonable,
    compute_artifact_digest,
)
from lawvm.finland.independent_predecessor_capture.validate import (
    BasePayloadComparison,
    CaptureValidationViolation,
    PayloadDiffClass,
    PayloadDiffRecord,
    assert_valid_capture,
    compare_capture_base_to_payload,
    compare_capture_bases,
    compare_ir_payloads_field_level,
    load_and_validate_jsonable,
    reseal_after_product_tamper_still_fails,
    scoped_comparison_blocking_records,
    scoped_comparison_is_clear,
    swap_work_products_breaks_linkage,
    validate_independent_predecessor_capture,
)

__all__ = (
    "AssessedSourceHorizon",
    "BANKED_DIR",
    "BasePayloadComparison",
    "CAPTURE_PROFILE_ID",
    "CAPTURE_PROFILE_VERSION",
    "CAPTURE_WORK_IDS",
    "CONTROL_WORK_IDS",
    "CaptureAccounting",
    "CaptureOverallDisposition",
    "CapturePhaseDisposition",
    "CapturePhaseResult",
    "CaptureValidationViolation",
    "CorrespondenceRecord",
    "CorrespondenceStatus",
    "FrozenInputManifest",
    "HorizonAssessment",
    "HorizonEvidenceKind",
    "IndependentPredecessorCapture",
    "InvocationRecord",
    "OldBaseProduct",
    "OldSeedProduct",
    "PRIMARY_WORK_ID",
    "PayloadDiffClass",
    "PayloadDiffRecord",
    "REPLICATION_WORK_ID",
    "SCHEMA_ID",
    "SeedDateState",
    "SeedProductKind",
    "SourceBasisKind",
    "SourceBasisRecord",
    "SourceToOldAnchor",
    "assert_valid_capture",
    "banked_path",
    "capture_from_jsonable",
    "capture_native_xml_static_seed",
    "capture_to_jsonable",
    "compare_capture_base_to_payload",
    "compare_capture_bases",
    "compare_ir_payloads_field_level",
    "compute_artifact_digest",
    "load_and_validate_jsonable",
    "read_banked_capture",
    "read_capture",
    "reseal_after_product_tamper_still_fails",
    "scoped_comparison_blocking_records",
    "scoped_comparison_is_clear",
    "swap_work_products_breaks_linkage",
    "validate_independent_predecessor_capture",
    "write_capture",
)
