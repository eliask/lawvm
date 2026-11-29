"""Check the shared occupancy policy against its production transition table."""
from z3 import And, If, Int, IntVal, Or, Solver, unsat

from lawvm.core.occupancy import (
    InvalidOccupancyTransition,
    OccupancyAction,
    OccupancyClass,
    VALID_TRANSITIONS,
    validate_transition,
)


def prove_all() -> dict[str, bool]:
    states = {state: index for index, state in enumerate(OccupancyClass)}
    actions = {action: index for index, action in enumerate(OccupancyAction)}
    state, action = Int("state"), Int("action")
    invalid = -1
    after = IntVal(invalid)
    for (op, before), result in VALID_TRANSITIONS.items():
        after = If(And(action == actions[op], state == states[before]), states[result], after)

    absent = states[OccupancyClass.ABSENT]
    live = states[OccupancyClass.SUBSTANTIVE]
    tombstone = states[OccupancyClass.TOMBSTONE]
    scaffold = states[OccupancyClass.SCAFFOLD]
    insert = actions[OccupancyAction.INSERT]
    replace = actions[OccupancyAction.REPLACE]
    repeal = actions[OccupancyAction.REPEAL]

    solver = Solver()
    solver.add(Or(*(state == n for n in states.values())))
    solver.add(Or(*(action == n for n in actions.values())))
    results: dict[str, bool] = {}

    def prove(name, *counterexample):
        solver.push()
        solver.add(*counterexample)
        if solver.check() != unsat:
            raise AssertionError(f"{name}: {solver.model()}")
        solver.pop()
        results[name] = True

    prove(
        "P5_insert_on_absent", action == insert,
        after != If(Or(state == absent, state == tombstone, state == scaffold), live, invalid),
    )
    prove("P6_replace_only_from_substantive", action == replace, after != If(state == live, live, invalid))
    prove(
        "P7_repeal_to_tombstone", action == repeal,
        after != If(Or(state == live, state == tombstone), tombstone, invalid),
    )
    # Re-enactment in this table is an INSERT into a tombstone.
    prove(
        "P8_reenact_to_substantive",
        Or(And(state == tombstone, action == insert, after != live),
           And(action == actions[OccupancyAction.REENACT], after != invalid)),
    )
    prove("P9_tombstone_never_becomes_absent", state == tombstone, after == absent)

    # Check every pair, including actions with no rows, against the actual
    # validator. This also checks the encoding of the invalid outcome.
    disagreements = []
    for before in OccupancyClass:
        for op in OccupancyAction:
            try:
                expected = states[validate_transition(op, before)]
            except InvalidOccupancyTransition:
                expected = invalid
            disagreements.append(And(state == states[before], action == actions[op], after != expected))
    prove("P10_transition_total", Or(*disagreements))
    return results


if __name__ == "__main__":
    for name in prove_all():
        print(f"{name}: PROVED")
