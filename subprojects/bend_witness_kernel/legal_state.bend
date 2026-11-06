# ============================================================================
# Address-closed legal-state value model (EXPERIMENTAL — NO PRODUCTION
# AUTHORITY).  Contract: notes/LAWVM_LEGAL_STATE_VALUE_PROGRAM.md §2, §6.
#
#   declared loci = positively occupied (disjoint union) explicitly negative
#
# Every declared locus has exactly one account entry and it is decided (Pos
# or Neg); an unresolved / unavailable / contradicted locus, a missing
# entry, a duplicate entry, or an entry outside the declared universe
# prevents LegalStateProduced.  A missing positive entry never becomes an
# invented negative.  A body fragment names its domain and cannot fill a
# complete-statute slot.
# Production differential: diff_harness.py _occupancy_check (vs
# check_address_closed_profile) and _fragment_slot_check (vs the selected-cut
# slot premise).  V1 has positive occupancy only: Neg/Unres are model-only.
# ============================================================================

import Base

type Occ is Data:
  Pos{}
  Neg{}
  Unres{}

type Entry is Data:
  Entry{locus: Nat, occ: Occ}

def decided(+o: Occ) -> Bool:
  match o:
    case Pos{}:
      True{}
    case Neg{}:
      True{}
    case Unres{}:
      False{}

def count.hit(b: Bool, +n: Nat) -> Nat:
  match b:
    case True{}:
      (1n + n : Nat)
    case False{}:
      n

def count(+u: Nat, es: +List<Entry>) -> Nat:
  match es:
    case Nil{}:
      0n
    case Con{+e, +t}:
      match e:
        case Entry{+l, +o}:
          count.hit(Nat.is_eq(u, l), count(u, t))

# every entry for u is decided
def all_decided.hit(b: Bool, +o: Occ, +rest: Bool) -> Bool:
  match b:
    case True{}:
      decided(o) && rest
    case False{}:
      rest

def all_decided(+u: Nat, es: +List<Entry>) -> Bool:
  match es:
    case Nil{}:
      True{}
    case Con{+e, +t}:
      match e:
        case Entry{+l, +o}:
          all_decided.hit(Nat.is_eq(u, l), o, all_decided(u, t))

def locus_ok(+u: Nat, +es: +List<Entry>) -> Bool:
  Nat.is_eq(count(u, es), 1n) && all_decided(u, es)

def all_ok(us: +List<Nat>, +es: +List<Entry>) -> Bool:
  match us:
    case Nil{}:
      True{}
    case Con{+u, +t}:
      locus_ok(u, es) && all_ok(t, es)

def mem_nat(+u: Nat, us: +List<Nat>) -> Bool:
  match us:
    case Nil{}:
      False{}
    case Con{+v, +t}:
      Nat.is_eq(u, v) || mem_nat(u, t)

def closed(es: +List<Entry>, +us: +List<Nat>) -> Bool:
  match es:
    case Nil{}:
      True{}
    case Con{+e, +t}:
      match e:
        case Entry{+l, +o}:
          mem_nat(l, us) && closed(t, us)

# LegalStateProduced for a declared universe
def produced(+us: +List<Nat>, +es: +List<Entry>) -> Bool:
  all_ok(us, es) && closed(es, us)

# Profiles and slots: a complete-statute slot accepts only the full profile;
# a fragment slot accepts only a fragment of exactly its domain.
type Profile is Data:
  Full{}
  Fragment{domain: Nat}

type Slot is Data:
  FullSlot{}
  FragmentSlot{domain: Nat}

def fills(+s: Slot, +p: Profile) -> Bool:
  match s:
    case FullSlot{}:
      match p:
        case Full{}:
          True{}
        case Fragment{+d}:
          False{}
    case FragmentSlot{+d1}:
      match p:
        case Full{}:
          False{}
        case Fragment{+d2}:
          Nat.is_eq(d1, d2)
