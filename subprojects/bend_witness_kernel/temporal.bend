# ============================================================================
# Same-moment planning model (EXPERIMENTAL — NO PRODUCTION AUTHORITY)
#
# AGENTS §1.7 / design note §3 "use a partial order until an order is
# justified": production core/cross_act_same_moment.py detects a conflict
# for two ops with the same (effective date, structural target), distinct
# non-empty affecting acts, and incompatible whole-target payloads (REPEAL vs
# REPLACE, or two REPLACEs; two REPEALs are redundant, fragment actions never
# conflict).  core/op_ordering.py::_admit_same_moment_conflicts withholds
# both participants unless a validated precedence claim names the winning
# act, which is then placed last.
#
# Encoding: Nat codes, 0 = absent ("" date / empty path / "" act id).
# Laws (LAWS.bend): conflict_symmetric, same_act_never_conflicts,
# plan_order_independent, conflict_withheld_without_precedence,
# precedence_winner_last, precedence_nonparticipant_withheld.
# ============================================================================

import Base

type Act is Data:
  Repeal{}
  Replace{}
  Other{}

type Op is Data:
  Op{id: Nat, date: Nat, target: Nat, act: Nat, kind: Act}

def op.id(+o: Op) -> Nat:
  match o:
    case Op{+i, +d, +t, +a, +k}:
      i

def op.date(+o: Op) -> Nat:
  match o:
    case Op{+i, +d, +t, +a, +k}:
      d

def op.target(+o: Op) -> Nat:
  match o:
    case Op{+i, +d, +t, +a, +k}:
      t

def op.act(+o: Op) -> Nat:
  match o:
    case Op{+i, +d, +t, +a, +k}:
      a

def op.kind(+o: Op) -> Act:
  match o:
    case Op{+i, +d, +t, +a, +k}:
      k

def whole(+k: Act) -> Bool:
  match k:
    case Repeal{}:
      True{}
    case Replace{}:
      True{}
    case Other{}:
      False{}

def destr(+k: Act) -> Bool:
  match k:
    case Repeal{}:
      True{}
    case Replace{}:
      False{}
    case Other{}:
      False{}

# production _default_payloads_incompatible
def incompat(+a: Act, +b: Act) -> Bool:
  (whole(a) && whole(b)) && Bool.not(destr(a) && destr(b))

def nz(+n: Nat) -> Bool:
  Bool.not(Nat.is_eq(n, 0n))

# the record takes part in same-moment bucketing (dated, targeted, act id)
def live(+o: Op) -> Bool:
  (nz(op.date(o)) && nz(op.target(o))) && nz(op.act(o))

def same_key(+l: Op, +r: Op) -> Bool:
  Nat.is_eq(op.date(l), op.date(r)) && Nat.is_eq(op.target(l), op.target(r))

def act_ne(+l: Op, +r: Op) -> Bool:
  Bool.not(Nat.is_eq(op.act(l), op.act(r)))

def conflict(+l: Op, +r: Op) -> Bool:
  ((same_key(l, r) && act_ne(l, r)) && incompat(op.kind(l), op.kind(r))) && (live(l) && live(r))

# Planner outcome for a same-moment pair; w = validated winner act (0: none).
type Plan is Data:
  Withheld{}
  Last{id: Nat}
  Independent{}

def plan.win(a: Bool, b: Bool, +il: Nat, +ir: Nat) -> Plan:
  match a:
    case True{}:
      Last{il}
    case False{}:
      match b:
        case True{}:
          Last{ir}
        case False{}:
          Withheld{}

def plan.pick(c: Bool, +l: Op, +r: Op, +w: Nat) -> Plan:
  match c:
    case False{}:
      Independent{}
    case True{}:
      plan.win(Nat.is_eq(w, op.act(l)), Nat.is_eq(w, op.act(r)), op.id(l), op.id(r))

def plan2(+l: Op, +r: Op, +w: Nat) -> Plan:
  plan.pick(conflict(l, r), l, r, w)

def plan_code(+p: Plan) -> Nat:
  match p:
    case Withheld{}:
      0n
    case Last{+i}:
      1n
    case Independent{}:
      2n
