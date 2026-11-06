# ============================================================================
# Sorted insertion (EXPERIMENTAL — NO PRODUCTION AUTHORITY).  Transcribes
# src/lawvm/core/tree_ops.py::_insert_child_sorted, the child-list primitive
# behind insert_sorted and move_at_witnessed: the new child goes immediately
# before the first sibling of the same kind whose sort key is strictly
# greater than its own; with no such sibling it is appended.
#
# A child is C{kind, key, id}: kind and the sort key are Nat codes (the
# harness encodes production default_label_sort_key by rank), id is the
# child's identity in the differential.
# ============================================================================

import Base

type C is Data:
  C{kind: Nat, key: Nat, id: Nat}

def c.kind(+c: C) -> Nat:
  match c:
    case C{+k, +s, +i}:
      k

def c.key(+c: C) -> Nat:
  match c:
    case C{+k, +s, +i}:
      s

def c.id(+c: C) -> Nat:
  match c:
    case C{+k, +s, +i}:
      i

# insert before c here?
def before(+c: C, +x: C) -> Bool:
  Nat.is_eq(c.kind(c), c.kind(x)) && Bool.not(Nat.is_le(c.key(c), c.key(x)))

def ins.go(b: Bool, +c: C, +t: +List<C>, +x: C, r: +List<C>) -> +List<C>:
  match b:
    case True{}:
      Con{x, Con{c, t}}
    case False{}:
      Con{c, r}

def ins(cs: +List<C>, +x: C) -> +List<C>:
  match cs:
    case Nil{}:
      Con{x, Nil{}}
    case Con{+c, +t}:
      ins.go(before(c, x), c, t, x, ins(t, x))

def len(xs: +List<C>) -> Nat:
  match xs:
    case Nil{}:
      0n
    case Con{+x, +t}:
      (1n + len(t) : Nat)

# remove the first child with identity i
def rm1.go(b: Bool, +c: C, +t: +List<C>, r: +List<C>) -> +List<C>:
  match b:
    case True{}:
      t
    case False{}:
      Con{c, r}

def rm1(xs: +List<C>, +i: Nat) -> +List<C>:
  match xs:
    case Nil{}:
      Nil{}
    case Con{+c, +t}:
      rm1.go(Nat.is_eq(c.id(c), i), c, t, rm1(t, i))

def mem_id(xs: +List<C>, +i: Nat) -> Bool:
  match xs:
    case Nil{}:
      False{}
    case Con{+c, +t}:
      Nat.is_eq(c.id(c), i) || mem_id(t, i)

def count_id.hit(b: Bool, +n: Nat) -> Nat:
  match b:
    case True{}:
      (1n + n : Nat)
    case False{}:
      n

def count_id(xs: +List<C>, +i: Nat) -> Nat:
  match xs:
    case Nil{}:
      0n
    case Con{+c, +t}:
      count_id.hit(Nat.is_eq(c.id(c), i), count_id(t, i))

# every child of kind k in xs has key >= m
def all_ge(+k: Nat, +m: Nat, xs: +List<C>) -> Bool:
  match xs:
    case Nil{}:
      True{}
    case Con{+c, +t}:
      (Bool.not(Nat.is_eq(c.kind(c), k)) || Nat.is_le(m, c.key(c))) && all_ge(k, m, t)

# the children of kind k appear in non-decreasing key order
def sorted(+k: Nat, xs: +List<C>) -> Bool:
  match xs:
    case Nil{}:
      True{}
    case Con{+c, +t}:
      (Bool.not(Nat.is_eq(c.kind(c), k)) || all_ge(k, c.key(c), t)) && sorted(k, t)

def ids(xs: +List<C>) -> List<Nat>:
  match xs:
    case Nil{}:
      Nil{}
    case Con{+c, +t}:
      Con{c.id(c), ids(t)}
