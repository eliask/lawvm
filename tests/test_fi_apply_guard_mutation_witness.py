"""Production-path witnesses for the FI apply-guard mutation campaign."""

from __future__ import annotations

import tests.test_fi_guard_liveness as fire_drills


def test_granularity_guard_witness() -> None:
    fire_drills.drill_granularity_escalation_at_op_apply_lane()


def test_payload_smuggling_guard_witness() -> None:
    fire_drills.drill_payload_smuggling_at_op_apply_lane()


def test_unstated_migration_guard_witness() -> None:
    fire_drills.drill_unstated_migration_at_op_apply_lane()
