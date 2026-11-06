# ============================================================================
# Selection / query model (EXPERIMENTAL — NO PRODUCTION AUTHORITY)
#
# 1. Derived label index (src/lawvm/core/tree_ops.py::build_label_index +
#    find_all(label_index=...)) versus the semantic traversal
#    (find_all without an index).  Index entry = (normalized key, raw path)
#    in pre-order; the unscoped lookup filters entries by key.
#    LAWS.index_lookup_agrees: a rebuilt index answers exactly what the
#    traversal answers.  Scoped lookup (look_scoped) is the index's
#    raw-strict-prefix filter; it is a model of the production index path
#    only — no scoped law is claimed.
#    Not represented: unlabeled children (production's index skips them;
#    the Nat label plane has no "no label" code).
#
# 2. Commitment strength: erase(t) drops attributes — the projection the V0
#    structural_subtree_hash commits (kind/label/text/children, attrs-blind).
#    kernel.node_eq is the full-value relation a facet-complete root must
#    separate (production canonical_state_head commits the full IR JSON).
#    LAWS.full_root_refines_v0: anything the full root identifies, V0
#    identifies.  LAWS.v0_conflates_restrict_start_date: the converse fails
#    on two nodes differing only in a RestrictStartDate-style attribute.
# ============================================================================

import Base
import ./kernel.bend as kernel

type Ent is Data:
  Ent{key: kernel.Step, path: kernel.Path()}

# normalized lookup key of a child: (kind, norm(label)) — production
# (_kind_str(kind), _norm(label)).
def nkey(+c: kernel.Tree) -> kernel.Step:
  match c:
    case kernel.N{+kind, +label, +text, +attrs, +kids}:
      kernel.Step{kind, kernel.norm(label)}
    case _:
      kernel.Step{0n, 0n}

def qmatch(+k: kernel.Step, +c: kernel.Tree) -> Bool:
  kernel.step_eq(k, nkey(c))

def hit(b: Bool, +p: kernel.Path(), +rest: +List<kernel.Path()>) -> +List<kernel.Path()>:
  match b:
    case True{}:
      p <> rest
    case False{}:
      rest

def ents_append(xs: +List<Ent>, +ys: +List<Ent>) -> +List<Ent>:
  match xs:
    case Nil{}:
      ys
    case Con{+h, +t}:
      h <> ents_append(t, ys)

# build_label_index: pre-order (key, raw path) for every child below t.
def idx(t: kernel.Tree, +base: kernel.Path()) -> +List<Ent>:
  match t:
    case kernel.N{+kind, +label, +text, +attrs, +kids}:
      idx(kids, base)
    case kernel.K{+h, +tl}:
      ents_append(Ent{nkey(h), kernel.steps_append(base, kernel.key_of(h) <> Nil{})}
                    <> idx(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{})),
                  idx(tl, base))
    case kernel.E{}:
      Nil{}

# find_all(label_index=idx) unscoped: entries whose key equals the query.
def look(es: +List<Ent>, +k: kernel.Step) -> +List<kernel.Path()>:
  match es:
    case Nil{}:
      Nil{}
    case Con{+e, +t}:
      match e:
        case Ent{+key, +p}:
          hit(kernel.step_eq(k, key), p, look(t, k))

# find_all without an index: pre-order traversal with the same match.
def trav(t: kernel.Tree, +base: kernel.Path(), +k: kernel.Step) -> +List<kernel.Path()>:
  match t:
    case kernel.N{+kind, +label, +text, +attrs, +kids}:
      trav(kids, base, k)
    case kernel.K{+h, +tl}:
      kernel.paths_append(hit(qmatch(k, h), kernel.steps_append(base, kernel.key_of(h) <> Nil{}),
                              trav(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{}), k)),
                          trav(tl, base, k))
    case kernel.E{}:
      Nil{}

# strict raw prefix: len(p) > len(s) and p[:len(s)] == s
def strict_prefix(s: kernel.Path(), +p: kernel.Path()) -> Bool:
  match s p:
    case Nil{} Con{+h, +t}:
      True{}
    case Con{+sh, +st} Con{+ph, +pt}:
      kernel.step_eq(sh, ph) && strict_prefix(st, pt)
    case _ _:
      False{}

def any_strict(ss: +List<kernel.Path()>, +p: kernel.Path()) -> Bool:
  match ss:
    case Nil{}:
      False{}
    case Con{+s, +t}:
      strict_prefix(s, p) || any_strict(t, p)

def keep_scoped(ps: +List<kernel.Path()>, +ss: +List<kernel.Path()>) -> +List<kernel.Path()>:
  match ps:
    case Nil{}:
      Nil{}
    case Con{+p, +t}:
      hit(any_strict(ss, p), p, keep_scoped(t, ss))

# find_all(label_index=idx, scope=...): targets with a scope entry as a
# strict raw ancestor (production index branch).
def scoped_or_empty(ss: +List<kernel.Path()>, +ts: +List<kernel.Path()>) -> +List<kernel.Path()>:
  match ss:
    case Nil{}:
      Nil{}
    case Con{+h, +t}:
      keep_scoped(ts, h <> t)

def look_scoped(+es: +List<Ent>, +ks: kernel.Step, +kt: kernel.Step) -> +List<kernel.Path()>:
  scoped_or_empty(look(es, ks), look(es, kt))

# Semantic scoped lookup: a target answers when some STRICT ancestor on its
# raw path has the scope's normalized key.  nstep = the normalized key of a
# raw step (nkey(c) == nstep(key_of(c)) for every child).
def nstep(+s: kernel.Step) -> kernel.Step:
  match s:
    case kernel.Step{+k, +l}:
      kernel.Step{k, kernel.norm(l)}

def any_norm(+ks: kernel.Step, p: kernel.Path()) -> Bool:
  match p:
    case Nil{}:
      False{}
    case Con{+h, +t}:
      kernel.step_eq(ks, nstep(h)) || any_norm(ks, t)

def anc.go(+ks: kernel.Step, t: kernel.Path(), +h: kernel.Step) -> Bool:
  match t:
    case Nil{}:
      False{}
    case Con{+h2, +t2}:
      kernel.step_eq(ks, nstep(h)) || anc.go(ks, t2, h2)

# a strict ancestor step of p (p's last step excluded) normalizes to ks
def anc(+ks: kernel.Step, p: kernel.Path()) -> Bool:
  match p:
    case Nil{}:
      False{}
    case Con{+h, +t}:
      anc.go(ks, t, h)

def trav_sc(t: kernel.Tree, +base: kernel.Path(), +ks: kernel.Step, +kt: kernel.Step) -> +List<kernel.Path()>:
  match t:
    case kernel.N{+kind, +label, +text, +attrs, +kids}:
      trav_sc(kids, base, ks, kt)
    case kernel.K{+h, +tl}:
      kernel.paths_append(hit(qmatch(kt, h) && anc(ks, kernel.steps_append(base, kernel.key_of(h) <> Nil{})),
                              kernel.steps_append(base, kernel.key_of(h) <> Nil{}),
                              trav_sc(h, kernel.steps_append(base, kernel.key_of(h) <> Nil{}), ks, kt)),
                          trav_sc(tl, base, ks, kt))
    case kernel.E{}:
      Nil{}

# exact (ordered, multiplicity-preserving) answer equality, for differentials
def plist_eq(+a: +List<kernel.Path()>, +b: +List<kernel.Path()>) -> Bool:
  match a b:
    case Nil{} Nil{}:
      True{}
    case Con{+x, +xt} Con{+y, +yt}:
      kernel.path_eq(x, y) && plist_eq(xt, yt)
    case _ _:
      False{}

# ---------------------------------------------------------------------------
# Commitment strength
# ---------------------------------------------------------------------------

def erase(t: kernel.Tree) -> kernel.Tree:
  match t:
    case kernel.N{+kind, +label, +text, +attrs, +kids}:
      kernel.N{kind, label, text, Nil{}, erase(kids)}
    case kernel.K{+h, +tl}:
      kernel.K{erase(h), erase(tl)}
    case kernel.E{}:
      kernel.E{}

def imp(+a: Bool, +b: Bool) -> Bool:
  Bool.not(a) || b

# V0 (attrs-blind) identifies a and b while the full value separates them.
def v0_conflates(+a: kernel.Tree, +b: kernel.Tree) -> Bool:
  kernel.node_eq(erase(a), erase(b)) && Bool.not(kernel.node_eq(a, b))

# Two sections differing only in one attribute value (attr key 1 stands for
# "RestrictStartDate", values 2 / 3 for two distinct dates).
def rsd_a() -> kernel.Tree:
  kernel.N{1n, 1n, 0n, kernel.Attr{1n, 2n} <> Nil{}, kernel.E{}}

def rsd_b() -> kernel.Tree:
  kernel.N{1n, 1n, 0n, kernel.Attr{1n, 3n} <> Nil{}, kernel.E{}}

# raw-path lookup outcomes, for differentials (node_at is the raw unique walk)
def at_is(+m: Maybe<&2, kernel.Tree>, +n: kernel.Tree) -> Bool:
  match m:
    case Some{+x}:
      kernel.node_eq(x, n)
    case None{}:
      False{}

def at_none(+m: Maybe<&2, kernel.Tree>) -> Bool:
  match m:
    case Some{+x}:
      False{}
    case None{}:
      True{}
