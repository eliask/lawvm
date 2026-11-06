# ============================================================================
# Point-in-time selection model (EXPERIMENTAL — NO PRODUCTION AUTHORITY)
#
# Transcribes the decision core of
# src/lawvm/finland/effective_time_programme_consumption.py (owned-history
# point-in-time selector): among an occurrence's owned history facts the
# fact with the greatest source_member_order is the selected cut (equal
# orders are refused as ambiguous); a committed or benign no-write fact is
# NOT_YET strictly before its transition instant and TRANSITION_SUCCESSOR on
# and after it; an unresolved required effect is NOT_YET only before a KNOWN
# activation and otherwise TRANSITION_UNRESOLVED; a proved exclusion is
# EXCLUDED_HISTORY_INPUT.  Instants are Nat codes ordered like ISO dates.
# MODEL-ONLY: no production differential (the selector's input carriers are
# not constructed by the harness).
# ============================================================================

import Base

type Inst is Data:
  Known{t: Nat}
  Unknown{}

type Fact is Data:
  Excl{order: Nat}
  Committed{order: Nat, inst: Nat}
  Benign{order: Nat, inst: Nat}
  Unres{order: Nat, act: Inst}

type St is Data:
  Excluded{}
  Unresolved{}
  Successor{}
  NotYet{}

def order(+f: Fact) -> Nat:
  match f:
    case Excl{+o}:
      o
    case Committed{+o, +i}:
      o
    case Benign{+o, +i}:
      o
    case Unres{+o, +a}:
      o

# NOT_YET iff as_of < instant
def at_instant(b: Bool) -> St:
  match b:
    case True{}:
      Successor{}
    case False{}:
      NotYet{}

def unres_known(b: Bool) -> St:
  match b:
    case True{}:
      Unresolved{}
    case False{}:
      NotYet{}

def unres_at(+a: Inst, +as_of: Nat) -> St:
  match a:
    case Known{+t}:
      unres_known(Nat.is_le(t, as_of))
    case Unknown{}:
      Unresolved{}

def status(+f: Fact, +as_of: Nat) -> St:
  match f:
    case Excl{+o}:
      Excluded{}
    case Committed{+o, +i}:
      at_instant(Nat.is_le(i, as_of))
    case Benign{+o, +i}:
      at_instant(Nat.is_le(i, as_of))
    case Unres{+o, +a}:
      unres_at(a, as_of)

def is_successor(+s: St) -> Bool:
  match s:
    case Successor{}:
      True{}
    case _:
      False{}

# Selection between two owned facts of one occurrence.
type Sel is Data:
  Ambiguous{}
  Chosen{f: Fact}

def select2.go(e: Bool, le: Bool, +a: Fact, +b: Fact) -> Sel:
  match e:
    case True{}:
      Ambiguous{}
    case False{}:
      match le:
        case True{}:
          Chosen{b}
        case False{}:
          Chosen{a}

def select2(+a: Fact, +b: Fact) -> Sel:
  select2.go(Nat.is_eq(order(a), order(b)), Nat.is_le(order(a), order(b)), a, b)
