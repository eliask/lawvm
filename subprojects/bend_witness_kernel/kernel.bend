# ============================================================================
# LawVM structural-transition kernel — bounded Bend model (EXPERIMENTAL)
#
# Models src/lawvm/core/tree_ops.py witnessed copy-on-write ops and
# src/lawvm/core/mutation_boundary.py changed-path accounting over immutable
# IRNode trees.  NO PRODUCTION AUTHORITY: this is a semantic model only.
#
# Representation map (documented boundaries):
#   IRNode{kind,label,text,attrs,children} -> Tree = N{kind,label,text,attrs,kids}
#   children tuple                        -> K{head,tail} / E{} chain (same type)
#   TreePath tuple[(kind,label)]          -> +List<Step>, Step{kind,label}
#   label None / ""                       -> "" (Python `label or ""`)
#   attrs Mapping[str,JsonValue]          -> sorted assoc list of Attr{k,v};
#      string-valued attrs only (bounded profile)
#   MissingPathError / AmbiguousLookupError -> Missing / Ambiguous terminals
#   WriteReceipt.declared_footprint       -> the receipt's observed field
#      (== diff(t,after) by construction, mirroring receipt_from_diff)
#   diff_ir_paths                         -> diff (conservative duplicate-key
#      collapse; stable-eId pairing descent NOT modeled -> strictly coarser,
#      identical on unique-keyed sibling lists)
#   normalized label match (_match_label) -> ASCII subset of Python _norm
#      (keeps [0-9A-Za-z_], lowercases; Unicode \w outside profile)
#   production remove-at-root IndexError  -> typed Missing (fail-loud, not
#      an untyped crash)
# ============================================================================

import Base

type Step is Data:
  Step{kind: Nat, label: Nat}

type Attr is Data:
  Attr{key: Nat, value: Nat}

type Tree is Data:
  N{kind: Nat, label: Nat, text: Nat, attrs: +List<Attr>, kids: Tree}
  K{head: Tree, tail: Tree}
  E{}

# ---------------------------------------------------------------------------
# Label normalization (ASCII subset of _norm: keep [0-9A-Za-z_], lowercase)
# ---------------------------------------------------------------------------

type URes is Data:
  UResolved{node: Tree}
  UMissing{}
  UAmbiguous{}

type UTag is Data:
  UTR{}
  UTM{}
  UTA{}

type Bind is Data:
  Bound{spine: Path(), node: Tree}
  BMissing{}
  BAmbiguous{}

type BTag is Data:
  BTBound{}
  BTMissing{}
  BTAmbiguous{}

type Edit is Data:
  Replace{content: Tree}
  Remove{}
  InsertAfter{anchor_label: Nat, content: Tree}

type SpineNode is Data:
  SN{spine: Path(), node: Tree}

type PathPair is Data:
  PP{cov: +List<Path()>, un: +List<Path()>}

type ReplayOut is Data:
  ROut{tree: Tree, results: +List<WriteResult>}

# ws: witnessed spine write.  Descends the RAW spine; at each level picks the
# first raw match whose rest is writable — mirrors replace_at's
# first-match-with-resolvable-rest.  A spine that fails mid-way no-ops
# (replace_at leaves unmatched prefixes unchanged).

type WriteResult is Data:
  Written{
    after: Tree,
    bound: Path(),
    landed: Maybe<&2, Path()>,
    observed: +List<Path()>,
    covered: +List<Path()>,
    unexplained: +List<Path()>,
    blocking: Bool}
  Missing{declared: Path()}
  Ambiguous{declared: Path()}
  Rejected{declared: Path()}

type RTag is Data:
  RTWritten{}
  RTMissing{}
  RTAmbiguous{}
  RTRejected{}

type ROp is Data:
  ROp{declared: Path(), edit: Edit}

def Path() -> Data:
  +List<Step>

# IR tree: N = an IRNode (kind,label,text,attrs,kids); K/E = the children
# cons-list inside the same datatype so every tree recursion is a single
# structural recursion on one argument (Bend has no mutual recursion).

# Label-normalization model: `norm(n) = n / 10` is the provable analogue of
# Python `_norm` (distinct raw labels can share a normalized form, e.g. a
# "2."-style label code 20 -> 2).  Bounded, documented mapping.

def norm(+n: Nat) -> Nat:
  Nat.sub(n, (9n * Nat.div(n, 10n) : Nat))

# ---------------------------------------------------------------------------
# Step / path helpers (self-recursion inside && || cons; no helper cycles)
# ---------------------------------------------------------------------------

# Production _kind_matches (raw str eq) && _match_label (normalized label).

def step_eq(a: Step, b: Step) -> Bool:
  match a b:
    case Step{+ak, +al} Step{+bk, +bl}:
      Nat.is_eq(ak, bk) && Nat.is_eq(al, bl)

# Well-formedness: every K-chain element is an N node (production
# children tuple[IRNode] elements are always nodes).  Confinement laws
# quantify over well-formed trees only.

def is_N(c: Tree) -> Bool:
  match c:
    case N{+kind, +label, +text, +attrs, +kids}:
      True{}
    case _:
      False{}

# is_KE: sibling-list tails are proper chains (K cons cells or E) — never
# bare nodes.  Production children is a tuple, so tails cannot be N.

def is_KE(t: Tree) -> Bool:
  match t:
    case K{+h, +tl}:
      True{}
    case E{}:
      True{}
    case _:
      False{}

def wf(t: Tree) -> Bool:
  match t:
    case N{+kind, +label, +text, +attrs, +kids}:
      is_KE(kids) && wf(kids)
    case K{+h, +tl}:
      is_N(h) && wf(h) && is_KE(tl) && wf(tl)
    case _:
      True{}

def count_step.hit(hit: Bool, +t: Nat) -> Nat:
  match hit:
    case True{}:
      (1n + t : Nat)
    case False{}:
      t

def count_step(+k: Step, xs: +List<Step>) -> Nat:
  match xs:
    case Nil{}:
      0n
    case Con{+h, +t}:
      count_step.hit(step_eq(k, h), count_step(k, t))

def mem_step(+s: Step, xs: +List<Step>) -> Bool:
  match xs:
    case Nil{}:
      False{}
    case Con{+h, +t}:
      step_eq(s, h) || mem_step(s, t)

def keys_has_dup(xs: +List<Step>) -> Bool:
  match xs:
    case Nil{}:
      False{}
    case Con{+h, +t}:
      mem_step(h, t) || keys_has_dup(t)

def attr_eq(a: Attr, b: Attr) -> Bool:
  match a b:
    case Attr{+ak, +av} Attr{+bk, +bv}:
      Nat.is_eq(ak, bk) && Nat.is_eq(av, bv)

def attrs_eq(a: +List<Attr>, b: +List<Attr>) -> Bool:
  match a b:
    case Nil{} Nil{}:
      True{}
    case Con{+ha, +ta} Con{+hb, +tb}:
      attr_eq(ha, hb) && attrs_eq(ta, tb)
    case _ _:
      False{}

# NodeShapeSignature equality: kind, label, text, attrs — NOT children.

def shape_eq(a: Tree, b: Tree) -> Bool:
  match a b:
    case N{+ak, +al, +ax, +aa, +ak2} N{+bk, +bl, +bx, +ba, +bk2}:
      Nat.is_eq(ak, bk) && Nat.is_eq(al, bl) && Nat.is_eq(ax, bx) && attrs_eq(aa, ba)
    case _ _:
      False{}

# Raw child key: (_kind_str(child.kind), child.label or "").

def key_of(c: Tree) -> Step:
  match c:
    case N{+kind, +label, +text, +attrs, +kids}:
      Step{kind, label}
    case _:
      Step{0n, 0n}

def node_eq(a: Tree, b: Tree) -> Bool:
  match a b:
    case N{+ak, +al, +ax, +aa, +akids} N{+bk, +bl, +bx, +ba, +bkids}:
      Nat.is_eq(ak, bk) && Nat.is_eq(al, bl) && Nat.is_eq(ax, bx) && attrs_eq(aa, ba) && node_eq(akids, bkids)
    case K{+ah, +at} K{+bh, +bt}:
      node_eq(ah, bh) && node_eq(at, bt)
    case E{} E{}:
      True{}
    case _ _:
      False{}

# ---------------------------------------------------------------------------
# Child key sequence & duplicate handling (mutation_boundary internals)
# ---------------------------------------------------------------------------

def kids_keys(kids: Tree) -> +List<Step>:
  match kids:
    case E{}:
      Nil{}
    case K{+h, +t}:
      key_of(h) <> kids_keys(t)
    case _:
      Nil{}

def keys_eq(a: +List<Step>, b: +List<Step>) -> Bool:
  match a b:
    case Nil{} Nil{}:
      True{}
    case Con{+ha, +ta} Con{+hb, +tb}:
      step_eq(ha, hb) && keys_eq(ta, tb)
    case _ _:
      False{}

# _duplicate_path_key_groups_are_unchanged: every child pair whose key is
# duplicated (count > 1 among the sibling keys) must be deep-equal.  With
# equal key sequences this is equivalent to the production group comparison.

def dup_pairs_ok.one(n: Nat, eq: Bool) -> Bool:
  match n:
    case 0n:
      True{}
    case 1n:
      True{}
    case _:
      eq

# ---------------------------------------------------------------------------
# The observed-diff (mutation_boundary.diff_ir_paths, conservative profile)
#
# Emitted paths use RAW (kind,label) keys.  When a path cannot uniquely name
# occurrences (duplicate sibling keys with a changed group), the diff reports
# the parent path — ambiguity degrades to a coarser path, never a silent pick.
# The production stable-eId pairing descent is NOT modeled: this diff is at
# least as conservative and agrees exactly on unique-keyed sibling lists.
#
# diff_from(b, a, base, dups): dups = sibling keys to SKIP in zip mode
# (the duplicate-key groups whose pairwise-equality was already proved).
# ---------------------------------------------------------------------------

def dup_pairs_ok(b: Tree, a: Tree, +bkeys: +List<Step>) -> Bool:
  match b a:
    case K{+bh, +bt} K{+ah, +at}:
      dup_pairs_ok.one(count_step(key_of(bh), bkeys), node_eq(bh, ah)) && dup_pairs_ok(bt, at, bkeys)
    case _ _:
      True{}

def paths_append(a: +List<Path()>, +b: +List<Path()>) -> +List<Path()>:
  match a:
    case Nil{}:
      b
    case Con{+h, +t}:
      h <> paths_append(t, b)

def diff_from.pair(ndup: Nat, +inner_pair: +List<Path()>, +inner_rest: +List<Path()>) -> +List<Path()>:
  match ndup:
    case 0n:
      paths_append(inner_pair, inner_rest)
    case 1n:
      paths_append(inner_pair, inner_rest)
    case _:
      inner_rest

def diff_from.dup(hasdup: Bool, same: Bool, groups_ok: Bool, base: Path(),
                  inner_nil: +List<Path()>, inner_dup: +List<Path()>) -> +List<Path()>:
  match hasdup:
    case False{}:
      inner_nil
    case True{}:
      match same:
        case True{}:
          Nil{}
        case False{}:
          match groups_ok:
            case False{}:
              base <> Nil{}
            case True{}:
              inner_dup

def diff_from.shape(same_shape: Bool, same_keys: Bool, +base: Path(), r: +List<Path()>) -> +List<Path()>:
  match same_shape:
    case False{}:
      base <> Nil{}
    case True{}:
      match same_keys:
        case False{}:
          base <> Nil{}
        case True{}:
          r

def res_walk.hit.last(hit: Bool, +h: Tree, alt: Maybe<&2, SpineNode>) -> Maybe<&2, SpineNode>:
  match hit:
    case False{}:
      alt
    case True{}:
      Some{SN{key_of(h) <> Nil{}, h}}

def res_walk.pack(h: Tree, deeper: Maybe<&2, SpineNode>, alt: Maybe<&2, SpineNode>) -> Maybe<&2, SpineNode>:
  match deeper:
    case Some{+p}:
      match p:
        case SN{+sp, +n}:
          Some{SN{key_of(h) <> sp, n}}
    case None{}:
      alt

def res_walk.hit.deep(hit: Bool, h: Tree, deeper: Maybe<&2, SpineNode>, +alt: Maybe<&2, SpineNode>) -> Maybe<&2, SpineNode>:
  match hit:
    case False{}:
      alt
    case True{}:
      res_walk.pack(h, deeper, alt)

def res_walk.hit(+h: Tree, rest: Path(), +alt: Maybe<&2, SpineNode>,
                 deeper: Maybe<&2, SpineNode>, +hit: Bool) -> Maybe<&2, SpineNode>:
  match rest:
    case Nil{}:
      res_walk.hit.last(hit, h, alt)
    case Con{+h_, +t_}:
      res_walk.hit.deep(hit, h, deeper, alt)

def steps_append(a: Path(), +b: Path()) -> Path():
  match a:
    case Nil{}:
      b
    case Con{+h, +t}:
      h <> steps_append(t, b)

def diff_from(+b: Tree, +a: Tree, +base: Path(), +dups: +List<Step>) -> +List<Path()>:
  match b a:
    case N{+bk, +bl, +bx, +ba, +bkids} N{+ak, +al, +ax, +aa, +akids}:
      diff_from.shape(shape_eq(b, a), keys_eq(kids_keys(bkids), kids_keys(akids)), base,
        diff_from.dup(keys_has_dup(kids_keys(bkids)), node_eq(b, a),
                      dup_pairs_ok(bkids, akids, kids_keys(bkids)), base,
                      diff_from(bkids, akids, base, Nil{}),
                      diff_from(bkids, akids, base, kids_keys(bkids))))
    case K{+bh, +bt} K{+ah, +at}:
      diff_from.pair(count_step(key_of(bh), dups),
                     diff_from(bh, ah, steps_append(base, key_of(bh) <> Nil{}), dups),
                     diff_from(bt, at, base, dups))
    case E{} E{}:
      Nil{}
    case _ _:
      base <> Nil{}

# ---------------------------------------------------------------------------
# Resolution
# ---------------------------------------------------------------------------

# res_walk: production resolve() — first normalized (kind-eq, label-norm-eq)
# child whose remainder resolves, with backtracking — returning the RAW-key
# spine actually descended plus the resolved node.  Recursive results are
# passed eagerly into selector helpers (Bend bans mutual recursion).

def diff(b: Tree, a: Tree) -> +List<Path()>:
  diff_from(b, a, Nil{}, Nil{})

def step_norm_match(ck: Nat, cl: Nat, s: Step) -> Bool:
  match s:
    case Step{+sk, +sl}:
      Nat.is_eq(ck, sk) && Nat.is_eq(norm(cl), norm(sl))

# Raw diff/receipt equality: (_kind_str, label or "") exact.

def res_walk.kid(+h: Tree, step: Step, rest: Path(), +alt: Maybe<&2, SpineNode>,
                 deeper: Maybe<&2, SpineNode>) -> Maybe<&2, SpineNode>:
  match h:
    case N{+kind, +label, +text, +attrs, +kids}:
      res_walk.hit(h, rest, alt, deeper, step_norm_match(kind, label, step))
    case _:
      alt

def res_walk(t: Tree, +path: Path()) -> Maybe<&2, SpineNode>:
  match t:
    case N{+kind, +label, +text, +attrs, +kids}:
      match path:
        case Nil{}:
          Some{SN{Nil{}, N{kind, label, text, attrs, kids}}}
        case Con{+h_, +t_}:
          res_walk(kids, path)
    case K{+h, +tl}:
      match path:
        case Nil{}:
          None{}
        case Con{+step, +rest}:
          res_walk.kid(h, step, rest, res_walk(tl, path), res_walk(h, rest))
    case _:
      None{}

def step_raw_eq(ck: Nat, cl: Nat, s: Step) -> Bool:
  match s:
    case Step{+sk, +sl}:
      Nat.is_eq(ck, sk) && Nat.is_eq(cl, sl)

def path_eq(a: Path(), b: Path()) -> Bool:
  match a b:
    case Nil{} Nil{}:
      True{}
    case Con{+ha, +ta} Con{+hb, +tb}:
      step_eq(ha, hb) && path_eq(ta, tb)
    case _ _:
      False{}

def path_parent.tail(t: Path(), h: Step) -> Path():
  match t:
    case Nil{}:
      Nil{}
    case Con{+h2, +t2}:
      h <> path_parent.tail(t2, h2)

def path_parent(p: Path()) -> Path():
  match p:
    case Nil{}:
      Nil{}
    case Con{+h, +t}:
      path_parent.tail(t, h)

def path_last.go(t: Path(), h: Step) -> Step:
  match t:
    case Nil{}:
      h
    case Con{+h2, +t2}:
      path_last.go(t2, h2)

def is_prefix(a: Path(), b: Path()) -> Bool:
  match a b:
    case Nil{} _:
      True{}
    case Con{+ha, +ta} Con{+hb, +tb}:
      step_eq(ha, hb) && is_prefix(ta, tb)
    case _ _:
      False{}

def path_last(p: Path()) -> Maybe<&2, Step>:
  match p:
    case Nil{}:
      None{}
    case Con{+h, +t}:
      Some{path_last.go(t, h)}

# bound_of(e,s): the declared boundary for a witnessed edit —
# replace/remove confine to parent(s); insert-after confines to s itself
# (the parent node that gains a child).

def bound_of(+e: Edit, +s: Path()) -> Path():
  match e:
    case Replace{+c}:
      path_parent(s)
    case Remove{}:
      path_parent(s)
    case InsertAfter{+al, +c}:
      s

# is_prefix(a, b): a is a prefix of b (incl. equal) — path_has_prefix shape.

# nodup_spine: no duplicate sibling keys at any level along the spine —
# the profile under which confinement is proved for d=Nil diff descents.

def nsp.hit(hit: Bool, deeper: Bool, alt: Bool) -> Bool:
  match hit:
    case True{}:
      deeper
    case False{}:
      alt

def nsp.child(h: Tree, step: Step, rest: Path(), +alt: Bool, deeper: Bool) -> Bool:
  match h:
    case N{+kind, +label, +text, +attrs, +kids}:
      nsp.hit(step_raw_eq(kind, label, step), deeper, alt)
    case _:
      alt

def nodup_spine(t: Tree, +spine: Path()) -> Bool:
  match t:
    case N{+kind, +label, +text, +attrs, +kids}:
      match spine:
        case Nil{}:
          True{}
        case Con{+step, +rest}:
          Bool.not(keys_has_dup(kids_keys(kids))) && nodup_spine(kids, spine)
    case K{+h, +tl}:
      match spine:
        case Nil{}:
          False{}
        case Con{+step, +rest}:
          Bool.not(keys_has_dup(kids_keys(t))) && nsp.child(h, step, rest, nodup_spine(tl, spine), nodup_spine(h, rest))
    case _:
      False{}

def mem_path(+q: Path(), ps: +List<Path()>) -> Bool:
  match ps:
    case Nil{}:
      False{}
    case Con{+h, +t}:
      path_eq(q, h) || mem_path(q, t)

def paths_length(ps: +List<Path()>) -> Nat:
  match ps:
    case Nil{}:
      0n
    case Con{+h, +t}:
      (1n + paths_length(t) : Nat)

def paths_head(ps: +List<Path()>) -> Maybe<&2, Path()>:
  match ps:
    case Nil{}:
      None{}
    case Con{+h, +t}:
      Some{h}

def paths_empty(ps: +List<Path()>) -> Bool:
  match ps:
    case Nil{}:
      True{}
    case Con{+h_, +t_}:
      False{}

def mem_nat(+s: Nat, xs: +List<Nat>) -> Bool:
  match xs:
    case Nil{}:
      False{}
    case Con{+h, +t}:
      Nat.is_eq(s, h) || mem_nat(s, t)

def nats_len(xs: +List<Nat>) -> Nat:
  match xs:
    case Nil{}:
      0n
    case Con{+h, +t}:
      (1n + nats_len(t) : Nat)

# ---------------------------------------------------------------------------
# Node shape / deep equality (mirrors _node_without_children, == on IRNode)
# ---------------------------------------------------------------------------

def kind_of(c: Tree) -> Nat:
  match c:
    case N{+kind, +label, +text, +attrs, +kids}:
      kind
    case _:
      0n
def kids_of(c: Tree) -> Tree:
  match c:
    case N{+kind, +label, +text, +attrs, +kids}:
      kids
    case _:
      E{}

def node_at.deep(r: Maybe<&2, Tree>, alt: Maybe<&2, Tree>) -> Maybe<&2, Tree>:
  match r:
    case Some{+n}:
      Some{n}
    case None{}:
      alt

def node_at.hit(hit: Bool, h: Tree, rest: Path(), deeper: Maybe<&2, Tree>, +alt: Maybe<&2, Tree>) -> Maybe<&2, Tree>:
  match hit:
    case False{}:
      alt
    case True{}:
      match rest:
        case Nil{}:
          Some{h}
        case Con{+h_, +t_}:
          node_at.deep(deeper, alt)

def node_at.child(+h: Tree, step: Step, rest: Path(), +alt: Maybe<&2, Tree>, deeper: Maybe<&2, Tree>) -> Maybe<&2, Tree>:
  match h:
    case N{+kind, +label, +text, +attrs, +kids}:
      node_at.hit(step_raw_eq(kind, label, step), h, rest, deeper, alt)
    case _:
      alt

def node_at(t: Tree, +spine: Path()) -> Maybe<&2, Tree>:
  match t:
    case N{+kind, +label, +text, +attrs, +kids}:
      match spine:
        case Nil{}:
          Some{N{kind, label, text, attrs, kids}}
        case Con{+h_, +t_}:
          node_at(kids, spine)
    case K{+h, +tl}:
      match spine:
        case Nil{}:
          None{}
        case Con{+step, +rest}:
          node_at.child(h, step, rest, node_at(tl, spine), node_at(h, rest))
    case _:
      None{}

# ---------------------------------------------------------------------------
# Raw unique-occurrence walk (resolve_unique_raw_occurrence)
# ---------------------------------------------------------------------------

def res.snd(w: Maybe<&2, SpineNode>) -> Maybe<&2, Tree>:
  match w:
    case Some{+p}:
      match p:
        case SN{+sp, +n}:
          Some{n}
    case None{}:
      None{}

# node_at: first RAW-key match descent (returns the subtree at a raw spine).

def res(t: Tree, path: Path()) -> Maybe<&2, Tree>:
  res.snd(res_walk(t, path))

def count_raw.hit(hit: Bool, tcount: Nat) -> Nat:
  match hit:
    case True{}:
      (1n + tcount : Nat)
    case False{}:
      tcount

# walks: count of complete raw-key walks through `path` (the production
# _walk_raw_occurrence_frontier's final frontier size, computed structurally).

def count_raw.go(h: Tree, step: Step, tcount: Nat) -> Nat:
  match h:
    case N{+kind, +label, +text, +attrs, +kids}:
      count_raw.hit(step_raw_eq(kind, label, step), tcount)
    case _:
      tcount

def count_raw(kids: Tree, +step: Step) -> Nat:
  match kids:
    case K{+h, +tl}:
      count_raw.go(h, step, count_raw(tl, step))
    case _:
      0n

def walks.hit(hit: Bool, dw: Nat, tw: Nat) -> Nat:
  match hit:
    case True{}:
      (dw + tw : Nat)
    case False{}:
      tw

def walks.kid(h: Tree, step: Step, dw: Nat, tw: Nat) -> Nat:
  match h:
    case N{+kind, +label, +text, +attrs, +kids}:
      walks.hit(step_raw_eq(kind, label, step), dw, tw)
    case _:
      tw

def walks(t: Tree, p: Path()) -> Nat:
  match t:
    case N{+kind, +label, +text, +attrs, +kids}:
      match p:
        case Nil{}:
          1n
        case Con{+h_, +t_}:
          walks(kids, p)
    case K{+h, +tl}:
      match p:
        case Nil{}:
          0n
        case Con{+step, +rest}:
          walks.kid(h, step, walks(h, rest), walks(tl, p))
    case _:
      0n

# branched: while the frontier stays <=1, does some step's matching-child
# count exceed 1?  (A frontier already >1 was flagged at formation; union
# branching can only newly appear as a single frontier node with >=2 matches.)

def branched.count(cm: Nat, scan: Bool) -> Bool:
  match cm:
    case 0n:
      False{}
    case 1n:
      scan
    case _:
      True{}

def branched.hit(hit: Bool, deeper: Bool, alt: Bool) -> Bool:
  match hit:
    case True{}:
      deeper
    case False{}:
      alt

def branched.child(h: Tree, step: Step, alt: Bool, deeper: Bool) -> Bool:
  match h:
    case N{+kind, +label, +text, +attrs, +kids}:
      branched.hit(step_raw_eq(kind, label, step), deeper, alt)
    case _:
      alt

def branched(t: Tree, p: Path()) -> Bool:
  match t:
    case N{+kind, +label, +text, +attrs, +kids}:
      match p:
        case Nil{}:
          False{}
        case Con{+step, +rest}:
          branched.count(count_raw(kids, step), branched(kids, p))
    case K{+h, +tl}:
      match p:
        case Nil{}:
          False{}
        case Con{+step, +rest}:
          branched.child(h, step, branched(tl, p), branched(h, rest))
    case _:
      False{}

def unique_tag(u: URes) -> UTag:
  match u:
    case UResolved{+n}:
      UTR{}
    case UMissing{}:
      UTM{}
    case UAmbiguous{}:
      UTA{}

def uresolved(u: URes) -> Bool:
  match u:
    case UResolved{+n}:
      True{}
    case _:
      False{}

def resolve_unique.node(n: Maybe<&2, Tree>) -> URes:
  match n:
    case Some{+x}:
      UResolved{x}
    case None{}:
      UMissing{}

def resolve_unique.dead(b: Bool) -> URes:
  match b:
    case True{}:
      UAmbiguous{}
    case False{}:
      UMissing{}

def resolve_unique.fin(w: Nat, b: Bool, n: Maybe<&2, Tree>) -> URes:
  match w:
    case 0n:
      resolve_unique.dead(b)
    case 1n:
      resolve_unique.node(n)
    case _:
      UAmbiguous{}

# resolve_unique_raw_occurrence: walks==1 -> Resolved; walks==0 -> Ambiguous
# if any prefix frontier branched else Missing; walks>=2 -> Ambiguous.

def resolve_unique(+t: Tree, +p: Path()) -> URes:
  resolve_unique.fin(walks(t, p), branched(t, p), node_at(t, p))

def unique_walk.count(n: Nat, scan: Bool) -> Bool:
  match n:
    case 1n:
      scan
    case _:
      False{}

def unique_walk.hit(hit: Bool, deeper: Bool, alt: Bool) -> Bool:
  match hit:
    case True{}:
      deeper
    case False{}:
      alt

def unique_walk.child(h: Tree, step: Step, rest: Path(), +alt: Bool, deeper: Bool) -> Bool:
  match h:
    case N{+kind, +label, +text, +attrs, +kids}:
      unique_walk.hit(step_raw_eq(kind, label, step), deeper, alt)
    case _:
      alt

def unique_walk(t: Tree, +spine: Path()) -> Bool:
  match t:
    case N{+kind, +label, +text, +attrs, +kids}:
      match spine:
        case Nil{}:
          True{}
        case Con{+step, +rest}:
          unique_walk.count(count_raw(kids, step), unique_walk(kids, spine))
    case K{+h, +tl}:
      match spine:
        case Nil{}:
          False{}
        case Con{+step, +rest}:
          unique_walk.child(h, step, rest, unique_walk(tl, spine), unique_walk(h, rest))
    case _:
      False{}

# ---------------------------------------------------------------------------
# Colliding bound check (_reject_colliding_bound_raw_labels): along the
# normalized-resolution spine, every step's normalized matches must share ONE
# raw label.  True = collision = Ambiguous before any write.
# ---------------------------------------------------------------------------

def all_unique(+t: Tree, ps: +List<Path()>) -> Bool:
  match ps:
    case Nil{}:
      True{}
    case Con{+p, +tl}:
      uresolved(resolve_unique(t, p)) && all_unique(t, tl)

# unique_walk: every spine step names exactly one raw-keyed sibling along the
# walk (the premise under which emitted diff paths stay inside the boundary).

def count_norm.hit(hit: Bool, +tcount: Nat) -> Nat:
  match hit:
    case True{}:
      (1n + tcount : Nat)
    case False{}:
      tcount

def count_norm.go(h: Tree, step: Step, +tcount: Nat) -> Nat:
  match h:
    case N{+kind, +label, +text, +attrs, +kids}:
      count_norm.hit(step_norm_match(kind, label, step), tcount)
    case _:
      tcount

def count_norm(kids: Tree, +step: Step) -> Nat:
  match kids:
    case K{+h, +tl}:
      count_norm.go(h, step, count_norm(tl, step))
    case _:
      0n

def nat_put_unique(+s: Nat, +xs: +List<Nat>) -> +List<Nat>:
  Bool.pick(+List<Nat>, mem_nat(s, xs), xs, s <> xs)

def norm_raw_labels.put(hit: Bool, label: Nat, +tl_labels: +List<Nat>) -> +List<Nat>:
  match hit:
    case True{}:
      nat_put_unique(label, tl_labels)
    case False{}:
      tl_labels

def norm_raw_labels.go(h: Tree, step: Step, +tl_labels: +List<Nat>) -> +List<Nat>:
  match h:
    case N{+kind, +label, +text, +attrs, +kids}:
      norm_raw_labels.put(step_norm_match(kind, label, step), label, tl_labels)
    case _:
      tl_labels

def norm_raw_labels.kids(+kids: Tree, +step: Step) -> +List<Nat>:
  match kids:
    case K{+h, +tl}:
      norm_raw_labels.go(h, step, norm_raw_labels.kids(tl, step))
    case _:
      Nil{}

def norm_raw_labels(+kids: Tree, step: Step) -> +List<Nat>:
  norm_raw_labels.kids(kids, step)

# First normalized-match child whose rest resolves — the child the resolver
# would pick (production's `selected` in _reject_colliding_bound_raw_labels).

def res_child.deep(h: Tree, r: Maybe<&2, Tree>, alt: Maybe<&2, Tree>) -> Maybe<&2, Tree>:
  match r:
    case Some{+n}:
      Some{h}
    case None{}:
      alt

def res_child.hit(tl: Tree, +h: Tree, hit: Bool, step: Step, rest: Path(), +alt: Maybe<&2, Tree>) -> Maybe<&2, Tree>:
  match hit:
    case False{}:
      alt
    case True{}:
      res_child.deep(h, res(h, rest), alt)

def res_child.go(tl: Tree, +h: Tree, +step: Step, rest: Path(), +alt: Maybe<&2, Tree>) -> Maybe<&2, Tree>:
  match h:
    case N{+kind, +label, +text, +attrs, +kids}:
      res_child.hit(tl, h, step_norm_match(kind, label, step), step, rest, alt)
    case _:
      alt

def res_child(kids: Tree, +step: Step, +rest: Path()) -> Maybe<&2, Tree>:
  match kids:
    case K{+h, +tl}:
      res_child.go(tl, h, step, rest, res_child(tl, step, rest))
    case _:
      None{}

def collide.pick(r: Maybe<&2, Tree>, deeper: Bool, alt: Bool) -> Bool:
  match r:
    case Some{+n}:
      deeper
    case None{}:
      alt

def collide.kidhit(hit: Bool, h: Tree, rest: Path(), deeper: Bool, alt: Bool) -> Bool:
  match hit:
    case False{}:
      alt
    case True{}:
      collide.pick(res(h, rest), deeper, alt)

def collide.kid(h: Tree, step: Step, rest: Path(), alt: Bool, deeper: Bool) -> Bool:
  match h:
    case N{+kind, +label, +text, +attrs, +kids}:
      collide.kidhit(step_norm_match(kind, label, step), h, rest, deeper, alt)
    case _:
      alt

def collide.next(rest: Path(), deeper: Bool) -> Bool:
  match rest:
    case Nil{}:
      False{}
    case Con{+h_, +t_}:
      deeper

def collide.lab(nlabels: Nat, rest: Path(), deeper: Bool) -> Bool:
  match nlabels:
    case 1n:
      collide.next(rest, deeper)
    case _:
      True{}

def collide.step(nmatch: Nat, nlabels: Nat, rest: Path(), deeper: Bool) -> Bool:
  match nmatch:
    case 0n:
      False{}
    case _:
      collide.lab(nlabels, rest, deeper)

# K-mode scans children for the FIRST normalized match whose rest resolves
# (the production `selected` child); the recursion descends into it.
def collide(+t: Tree, +p: Path()) -> Bool:
  match t:
    case N{+kind, +label, +text, +attrs, +kids}:
      match p:
        case Nil{}:
          False{}
        case Con{+step, +rest}:
          collide.step(count_norm(kids, step), nats_len(norm_raw_labels(kids, step)),
                       rest, collide(kids, p))
    case K{+h, +tl}:
      match p:
        case Nil{}:
          False{}
        case Con{+step, +rest}:
          collide.kid(h, step, rest, collide(tl, p), collide(h, rest))
    case _:
      False{}

def bind.go(col: Bool, w: Maybe<&2, SpineNode>) -> Bind:
  match col:
    case True{}:
      BAmbiguous{}
    case False{}:
      match w:
        case Some{+p}:
          match p:
            case SN{+sp, +n}:
              Bound{sp, n}
        case None{}:
          BMissing{}

def bind(+t: Tree, +declared: Path()) -> Bind:
  bind.go(collide(t, declared), res_walk(t, declared))

def bind_tag(b: Bind) -> BTag:
  match b:
    case Bound{+spine, +node}:
      BTBound{}
    case BMissing{}:
      BTMissing{}
    case BAmbiguous{}:
      BTAmbiguous{}

def btag_eq(a: BTag, b: BTag) -> Bool:
  match a b:
    case BTBound{} BTBound{}:
      True{}
    case BTMissing{} BTMissing{}:
      True{}
    case BTAmbiguous{} BTAmbiguous{}:
      True{}
    case _ _:
      False{}

# ---------------------------------------------------------------------------
# Edits and the witnessed write (tree_ops replace/remove/insert-relative)
# ---------------------------------------------------------------------------

def covered_by(+q: Path(), allowed: +List<Path()>) -> Bool:
  match allowed:
    case Nil{}:
      False{}
    case Con{+p, +t}:
      is_prefix(p, q) || covered_by(q, t)

# partition_changed_paths: (covered, unexplained) — every changed path lands
# in exactly one bucket.

def partition.fin(hit: Bool, +h: Path(), +cov: +List<Path()>, +un: +List<Path()>) -> PathPair:
  match hit:
    case True{}:
      PP{h <> cov, un}
    case False{}:
      PP{cov, h <> un}

def partition.put(hit: Bool, h: Path(), r: PathPair) -> PathPair:
  match r:
    case PP{+cov, +un}:
      partition.fin(hit, h, cov, un)

def ppart.cov(+p: PathPair) -> +List<Path()>:
  match p:
    case PP{+cov, +un}:
      cov

def ppart.un(+p: PathPair) -> +List<Path()>:
  match p:
    case PP{+cov, +un}:
      un

def count_path.step(pe: Bool, +tc: Nat) -> Nat:
  match pe:
    case True{}:
      (1n + tc : Nat)
    case False{}:
      tc

def count_path(+q: Path(), +xs: +List<Path()>) -> Nat:
  match xs:
    case Nil{}:
      0n
    case Con{+h, +t}:
      count_path.step(path_eq(q, h), count_path(q, t))

def partition(ps: +List<Path()>, +allowed: +List<Path()>) -> PathPair:
  match ps:
    case Nil{}:
      PP{Nil{}, Nil{}}
    case Con{+h, +t}:
      partition.put(covered_by(h, allowed), h, partition(t, allowed))

def ws.insert_hit(tl: Tree, +h: Tree, c: Tree, hit: Bool, tailw: Tree) -> Tree:
  match hit:
    case True{}:
      K{h, K{c, tl}}
    case False{}:
      K{h, tailw}

# ---------------------------------------------------------------------------
# Boundary, partition, receipt, audit, stage account
# ---------------------------------------------------------------------------

# operation_storage_boundary_prefixes (bounded): REPLACE -> {s} when the
# payload keeps the target key else {parent s}; REMOVE -> {parent s};
# INSERT-after -> {s} (the parent that gains a child).

def ws.insert_scan(tl: Tree, +h: Tree, ak: Nat, al: Nat, c: Tree, +tailw: Tree) -> Tree:
  match h:
    case N{+kind, +label, +text, +attrs, +kids}:
      ws.insert_hit(tl, h, c, step_norm_match(kind, label, Step{ak, al}), tailw)
    case _:
      K{h, tailw}

def ws.insert_kids(+kids: Tree, +ak: Nat, +al: Nat, +c: Tree) -> Tree:
  match kids:
    case K{+h, +tl}:
      ws.insert_scan(tl, h, ak, al, c, ws.insert_kids(tl, ak, al, c))
    case _:
      kids

def ws.insert(+p: Tree, al: Nat, +c: Tree) -> Tree:
  match p:
    case N{+kind, +label, +text, +attrs, +kids}:
      N{kind, label, text, attrs, ws.insert_kids(kids, kind_of(c), al, c)}
    case _:
      p

def ws.last(+tl: Tree, h: Tree, e: Edit) -> Tree:
  match e:
    case Replace{+c}:
      K{c, tl}
    case Remove{}:
      tl
    case InsertAfter{+al, +c}:
      K{ws.insert(h, al, c), tl}

# insert_relative_witnessed: the anchor is a normalized (content.kind,
# anchor_label) match inside the bound parent's children; apply checks
# exactly-one before write; ws inserts c right after the first match.

def ws.hit.last(hit: Bool, tl: Tree, +h: Tree, e: Edit, tailw: Tree) -> Tree:
  match hit:
    case False{}:
      K{h, tailw}
    case True{}:
      ws.last(tl, h, e)

def ws.deep(tl: Tree, h: Tree, deepw: Tree, tailw: Tree, r: Maybe<&2, Tree>) -> Tree:
  match r:
    case Some{+n}:
      K{deepw, tl}
    case None{}:
      K{h, tailw}

def ws.hit.deep(hit: Bool, tl: Tree, +h: Tree, deepw: Tree, +tailw: Tree, r: Maybe<&2, Tree>) -> Tree:
  match hit:
    case False{}:
      K{h, tailw}
    case True{}:
      ws.deep(tl, h, deepw, tailw, r)

def ws.hit(+tl: Tree, +h: Tree, +hit: Bool, +rest: Path(), e: Edit,
           +tailw: Tree, deepw: Tree) -> Tree:
  match rest:
    case Nil{}:
      ws.hit.last(hit, tl, h, e, tailw)
    case Con{+h_, +t_}:
      ws.hit.deep(hit, tl, h, deepw, tailw, node_at(h, rest))

def ws.scan(tl: Tree, +h: Tree, step: Step, rest: Path(), e: Edit,
            +tailw: Tree, deepw: Tree) -> Tree:
  match h:
    case N{+kind, +label, +text, +attrs, +kids}:
      ws.hit(tl, h, step_raw_eq(kind, label, step), rest, e, tailw, deepw)
    case _:
      K{h, tailw}

def ws.node(+t: Tree, e: Edit) -> Tree:
  match e:
    case Replace{+c}:
      c
    case Remove{}:
      t
    case InsertAfter{+al, +c}:
      ws.insert(t, al, c)

def ws(+t: Tree, +spine: Path(), +e: Edit) -> Tree:
  match t:
    case N{+kind, +label, +text, +attrs, +kids}:
      match spine:
        case Nil{}:
          ws.node(t, e)
        case Con{+h_, +t_}:
          N{kind, label, text, attrs, ws(kids, spine, e)}
    case K{+h, +tl}:
      match spine:
        case Nil{}:
          t
        case Con{+step, +rest}:
          ws.scan(tl, h, step, rest, e, ws(tl, step <> rest, e), ws(h, rest, e))
    case E{}:
      t

def allowed_prefixes.repl(+spine: Path(), same_key: Bool) -> +List<Path()>:
  match same_key:
    case True{}:
      spine <> Nil{}
    case False{}:
      path_parent(spine) <> Nil{}

def repl_same_key.go(last: Maybe<&2, Step>, ck: Step) -> Bool:
  match last:
    case Some{+s}:
      step_eq(ck, s)
    case None{}:
      False{}

def repl_same_key(c: Tree, spine: Path()) -> Bool:
  repl_same_key.go(path_last(spine), key_of(c))

def allowed_prefixes(e: Edit, +spine: Path()) -> +List<Path()>:
  match e:
    case Replace{+c}:
      allowed_prefixes.repl(spine, repl_same_key(c, spine))
    case Remove{}:
      path_parent(spine) <> Nil{}
    case InsertAfter{+al, +c}:
      spine <> Nil{}

def res_or_missing.go(r: Maybe<&2, Tree>, declared: Path()) -> Maybe<&2, Path()>:
  match r:
    case Some{+n}:
      Some{declared}
    case None{}:
      None{}

def res_or_missing(t: Tree, +declared: Path()) -> Maybe<&2, Path()>:
  res_or_missing.go(res(t, declared), declared)

def landed_of.go(h: Maybe<&2, Path()>, bound_res: Maybe<&2, Path()>) -> Maybe<&2, Path()>:
  match h:
    case Some{+p}:
      Some{p}
    case None{}:
      bound_res

def landed_of(observed: +List<Path()>, bound_res: Maybe<&2, Path()>) -> Maybe<&2, Path()>:
  landed_of.go(paths_head(observed), bound_res)

def maybepath_eq(a: Maybe<&2, Path()>, b: Maybe<&2, Path()>) -> Bool:
  match a b:
    case Some{+x} Some{+y}:
      path_eq(x, y)
    case None{} None{}:
      True{}
    case _ _:
      False{}

# ---------------------------------------------------------------------------
# Result algebra (semantic spine §4.4-§4.6 closed terminals + §3.3 account)
#
#   Written{after, bound, landed, observed, covered, unexplained, blocking}
#
# bound      = the declared path (WriteReceipt.bound_target_path)
# landed     = observed[0] | bound-if-resolved (landed_primary_path)
# observed   = diff(t,after) (declared_footprint — receipt records what landed)
# covered/unexplained = partition(observed, allowed_prefixes)  (§1.0)
# blocking   = unexplained divergence or unexplained paths -> blocking
#              residual (divergence_explained == False / boundary violation)
# ---------------------------------------------------------------------------

def result_tag(+o: WriteResult) -> RTag:
  match o:
    case Written{+a, +b, +l, +o, +c, +u, +bl}:
      RTWritten{}
    case Missing{+d}:
      RTMissing{}
    case Ambiguous{+d}:
      RTAmbiguous{}
    case Rejected{+d}:
      RTRejected{}

def rtag_eq(a: RTag, b: RTag) -> Bool:
  match a b:
    case RTWritten{} RTWritten{}:
      True{}
    case RTMissing{} RTMissing{}:
      True{}
    case RTAmbiguous{} RTAmbiguous{}:
      True{}
    case RTRejected{} RTRejected{}:
      True{}
    case _ _:
      False{}

def bound_path(declared: Path(), e: Edit) -> Path():
  match e:
    case Replace{+c}:
      declared
    case Remove{}:
      declared
    case InsertAfter{+al, +c}:
      steps_append(declared, key_of(c) <> Nil{})

def apply_edit.fin(t: Tree, +bound: Path(), spine: Path(), after: Tree,
                   observed: +List<Path()>, +landed: Maybe<&2, Path()>,
                   part: PathPair) -> WriteResult:
  match part:
    case PP{+cov, +un}:
      Written{after, bound, landed, observed, cov, un,
          Bool.not(maybepath_eq(landed, Some{bound})) || Bool.not(paths_empty(un))}

def apply_edit.land(+t: Tree, +declared: Path(), +e: Edit, +spine: Path(), after: Tree, +observed: +List<Path()>) -> WriteResult:
  apply_edit.fin(t, bound_path(declared, e), spine, after, observed,
                 landed_of(observed, res_or_missing(t, declared)),
                 partition(observed, allowed_prefixes(e, spine)))

def apply_edit.uniq2(ok: Bool, t: Tree, +declared: Path(), e: Edit, spine: Path(), after: Tree, observed: +List<Path()>) -> WriteResult:
  match ok:
    case True{}:
      apply_edit.land(t, declared, e, spine, after, observed)
    case False{}:
      Ambiguous{declared}

def apply_edit.uniq(+t: Tree, declared: Path(), e: Edit, spine: Path(), +after: Tree, +observed: +List<Path()>) -> WriteResult:
  apply_edit.uniq2(all_unique(t, observed) && all_unique(after, observed), t, declared, e, spine, after, observed)

def apply_edit.receipt(+t: Tree, declared: Path(), e: Edit, spine: Path(), +after: Tree) -> WriteResult:
  apply_edit.uniq(t, declared, e, spine, after, diff(t, after))

def apply_edit.write(+t: Tree, declared: Path(), +e: Edit, +spine: Path()) -> WriteResult:
  apply_edit.receipt(t, declared, e, spine, ws(t, spine, e))

# ---------------------------------------------------------------------------
# Replay fold (§1.8 conservation): every admitted op receives exactly one
# typed terminal; only Written advances the state.
# ---------------------------------------------------------------------------

def apply_edit.root(+spine: Path(), t: Tree, +declared: Path(), e: Edit) -> WriteResult:
  match spine:
    case Nil{}:
      Missing{declared}
    case Con{+h_, +t_}:
      apply_edit.write(t, declared, e, spine)

def apply_edit.anchor(t: Tree, +declared: Path(), e: Edit, spine: Path(), nanchors: Nat) -> WriteResult:
  match nanchors:
    case 1n:
      apply_edit.write(t, declared, e, spine)
    case _:
      Ambiguous{declared}

def apply_edit.bound(+t: Tree, +declared: Path(), +e: Edit, +spine: Path(), node: Tree) -> WriteResult:
  match e:
    case InsertAfter{+al, +c}:
      apply_edit.anchor(t, declared, e, spine, count_norm(kids_of(node), Step{kind_of(c), al}))
    case Remove{}:
      apply_edit.root(spine, t, declared, e)
    case Replace{+c}:
      apply_edit.write(t, declared, e, spine)

def apply_edit.go(t: Tree, +declared: Path(), e: Edit, b: Bind) -> WriteResult:
  match b:
    case BMissing{}:
      Missing{declared}
    case BAmbiguous{}:
      Ambiguous{declared}
    case Bound{+spine, +node}:
      apply_edit.bound(t, declared, e, spine, node)

def apply_edit(+t: Tree, +declared: Path(), e: Edit) -> WriteResult:
  apply_edit.go(t, declared, e, bind(t, declared))

def results_length(rs: +List<WriteResult>) -> Nat:
  match rs:
    case Nil{}:
      0n
    case Con{+h, +t}:
      (1n + results_length(t) : Nat)

def ops_length(ps: +List<ROp>) -> Nat:
  match ps:
    case Nil{}:
      0n
    case Con{+h, +t}:
      (1n + ops_length(t) : Nat)

def replay.out(o: WriteResult, t: Tree, k: Tree -> ReplayOut) -> ReplayOut:
  match o:
    case Written{+after, +b, +l, +ob, +cv, +un, +bl}:
      k(after)
    case _:
      k(t)

def replay.go(ops: +List<ROp>, +t: Tree, +acc: +List<WriteResult>) -> ReplayOut:
  match ops:
    case Nil{}:
      ROut{t, List.reverse(&2, WriteResult, acc)}
    case Con{+op, +rest}:
      match op:
        case ROp{+d, +e}:
          replay.out(apply_edit(t, d, e), t, u => replay.go(rest, u, apply_edit(t, d, e) <> acc))

def replay(t: Tree, ops: +List<ROp>) -> ReplayOut:
  replay.go(ops, t, Nil{})

# Content-sensitive transition/history support: the tree each result leaves
# behind, the independent sequential-application history, and ReplayOut
# accessors.

def wres.next_tree(+t: Tree, +o: WriteResult) -> Tree:
  match o:
    case Written{+after, +b, +l, +ob, +cv, +un, +bl}:
      after
    case _:
      t

def apply_seq(ops: +List<ROp>, +t: Tree) -> +List<WriteResult>:
  match ops:
    case Nil{}:
      Nil{}
    case Con{+op, +rest}:
      match op:
        case ROp{+d, +e}:
          apply_edit(t, d, e) <> apply_seq(rest, wres.next_tree(t, apply_edit(t, d, e)))

# apply_seq_o / rfinal_o: the same computations with the apply_edit result
# supplied as a parameter, so proofs can match on it.
def apply_seq_o(+o: WriteResult, +t: Tree, +rest: +List<ROp>) -> +List<WriteResult>:
  o <> apply_seq(rest, wres.next_tree(t, o))

def rfinal(ops: +List<ROp>, +t: Tree) -> Tree:
  match ops:
    case Nil{}:
      t
    case Con{+op, +rest}:
      match op:
        case ROp{+d, +e}:
          rfinal(rest, wres.next_tree(t, apply_edit(t, d, e)))

def rfinal_o(+o: WriteResult, +t: Tree, +rest: +List<ROp>) -> Tree:
  rfinal(rest, wres.next_tree(t, o))

def rout.tree(+r: ReplayOut) -> Tree:
  match r:
    case ROut{+t, +results}:
      t

def rout.results(+r: ReplayOut) -> +List<WriteResult>:
  match r:
    case ROut{+t, +results}:
      results

def replay_len(r: ReplayOut) -> Nat:
  match r:
    case ROut{+t, +results}:
      results_length(results)

def part_total(p: PathPair) -> Nat:
  match p:
    case PP{+cov, +un}:
      (paths_length(cov) + paths_length(un) : Nat)

# ---------------------------------------------------------------------------
# Machine-enforced input profile (see README): the Nat label codes
# 0..99 stand for the ASCII-safe label fragment the model's `norm` mirrors.
# Codes >= 100 are reserved for inputs whose production normalization
# semantics the model cannot represent (non-ASCII word chars, out-of-domain
# reorderings).  apply_guarded rejects them at the seam — enforcement, not
# prose.
# ---------------------------------------------------------------------------

def label_ok(+l: Nat) -> Bool:
  Nat.is_le(l, 99n)

def attrs_ok(xs: +List<Attr>) -> Bool:
  match xs:
    case Nil{}:
      True{}
    case Con{+h, +t}:
      match h:
        case Attr{+ak, +av}:
          label_ok(ak) && label_ok(av) && attrs_ok(t)

def in_profile(t: Tree) -> Bool:
  match t:
    case N{+kind, +label, +text, +attrs, +kids}:
      label_ok(kind) && label_ok(label) && label_ok(text) && attrs_ok(attrs) && in_profile(kids)
    case K{+h, +tl}:
      in_profile(h) && in_profile(tl)
    case _:
      True{}

def apply_guarded.go(ok: Bool, +t: Tree, +declared: Path(), e: Edit) -> WriteResult:
  match ok:
    case True{}:
      apply_edit(t, declared, e)
    case False{}:
      Rejected{declared}

# The enforced seam: out-of-profile inputs produce a typed Rejected terminal
# instead of a write verdict — they are refused, not silently modeled.

def apply_guarded(+t: Tree, +declared: Path(), e: Edit) -> WriteResult:
  apply_guarded.go(in_profile(t), t, declared, e)

# ---------------------------------------------------------------------------
# diff_positional: the exact positional report — plain positional diff with
# no duplicate-key collapse.  MODEL-SIDE report: it is not independently
# proven to be Python or legal "actual change"; production equivalence is
# not claimed.  Under a unique spine the ws write cannot change a duplicate
# group, so this report (unlike the conservative diff) stays inside the
# boundary: the conservative ancestor is an over-report of the observed
# footprint, not an actual write — see LAWS confined_*_positional.
# ---------------------------------------------------------------------------

def diff_positional(+b: Tree, +a: Tree, +base: Path()) -> +List<Path()>:
  match b a:
    case N{+bk, +bl, +bx, +ba, +bkids} N{+ak, +al, +ax, +aa, +akids}:
      diff_from.shape(shape_eq(b, a), keys_eq(kids_keys(bkids), kids_keys(akids)), base,
                      diff_positional(bkids, akids, base))
    case K{+bh, +bt} K{+ah, +at}:
      paths_append(diff_positional(bh, ah, steps_append(base, key_of(bh) <> Nil{})),
                   diff_positional(bt, at, base))
    case E{} E{}:
      Nil{}
    case _ _:
      base <> Nil{}

def diff_pos(b: Tree, +a: Tree) -> +List<Path()>:
  diff_positional(b, a, Nil{})

# ---------------------------------------------------------------------------
# Source-label plane (bounded): the Nat label codes 0..99 stand for the
# ASCII digit labels admitted by the declared encoding profile (the
# production label fragment diff_harness._lcode can encode):
#   "0".."9"     -> D1 d  -> code d
#   "00".."99"   -> D2 t o -> code 10*t+o   (leading zeros included)
#   "0.".."9."   -> DT d  -> code 10*d      (dotted forms)
#
# The encoding is NOT injective on this domain, and it is injective nowhere
# else either: "20" and "2." share code 20, "0" and "0." share code 0, and
# "0d" shares code d with "d".  Lbl makes the SOURCE side of the encoding a
# first-class model value so the exact conflation classes are proved, not
# asserted: enc_class_eq / norm_class_eq are the named relations that
# LAWS.bend ties to Nat.is_eq on enc and on nl.
#
# nl(l) is the model normalization of an admitted label, stated
# constructor-wise; LAWS.norm_code_exact proves nl(l) == norm(enc(l)),
# i.e. digit-sum normalization on 2-digit codes — strictly coarser than
# production _norm ("23" ~ "5" in the model; production keeps "23"/"5"
# distinct).  This plane is descriptive evidence about the encoding
# boundary; it has no production authority.
# ---------------------------------------------------------------------------

type Lbl is Data:
  D1{d: Nat}
  D2{t: Nat, o: Nat}
  DT{d: Nat}

def enc(+l: Lbl) -> Nat:
  match l:
    case D1{+d}:
      d
    case D2{+t, +o}:
      (10n * t + o : Nat)
    case DT{+d}:
      (10n * d : Nat)

def digit(+d: Nat) -> Bool:
  Nat.is_le(d, 9n)

# lbl_ok: digits are single-place — the D2 tens/ones and the DT digit
# positions must each be < 10 for the code map above to be the declared
# encoding (otherwise enc(D2 1 10) etc. would silently overlap other codes).
def lbl_ok(+l: Lbl) -> Bool:
  match l:
    case D1{+d}:
      digit(d)
    case D2{+t, +o}:
      digit(t) && digit(o)
    case DT{+d}:
      digit(d)

def nl(+l: Lbl) -> Nat:
  match l:
    case D1{+d}:
      d
    case D2{+t, +o}:
      (t + o : Nat)
    case DT{+d}:
      d

# enc_class_eq: the named "same Nat code" relation on source labels —
# equal digits modulo leading zeros ("d" ~ "0d"), plus the
# dot-vs-trailing-zero conflation ("d0" ~ "d.", and "0" ~ "0.").  These are
# exactly the labels the model cannot tell apart although production _norm
# CAN ("20" vs "2." normalize to "20"/"2" in production but encode to 20).
def enc_class_eq(+a: Lbl, +b: Lbl) -> Bool:
  match a b:
    case D1{+x} D1{+y}:
      Nat.is_eq(x, y)
    case D1{+x} D2{+t, +o}:
      Nat.is_eq(t, 0n) && Nat.is_eq(x, o)
    case D2{+t, +o} D1{+x}:
      Nat.is_eq(t, 0n) && Nat.is_eq(o, x)
    case D2{+t, +o} D2{+t2, +o2}:
      Nat.is_eq(t, t2) && Nat.is_eq(o, o2)
    case D1{+x} DT{+d}:
      Nat.is_eq(x, 0n) && Nat.is_eq(d, 0n)
    case DT{+d} D1{+x}:
      Nat.is_eq(d, 0n) && Nat.is_eq(x, 0n)
    case D2{+t, +o} DT{+d}:
      Nat.is_eq(o, 0n) && Nat.is_eq(t, d)
    case DT{+d} D2{+t, +o}:
      Nat.is_eq(o, 0n) && Nat.is_eq(d, t)
    case DT{+d} DT{+d2}:
      Nat.is_eq(d, d2)

# norm_class_eq: the named "model-normalizes-equal" relation on admitted
# source labels — equal digit sums ("to" ~ "t'o'" iff t+o == t'+o'),
# single-digit equality with both ("d" ~ "to" iff d == t+o, "d" ~ "e."
# iff d == e), and dotted equality with digit sums ("e." ~ "to" iff
# e == t+o).  LAWS.norm_code_class proves this coincides with
# Nat.is_eq(norm(enc a), norm(enc b)).
def norm_class_eq(+a: Lbl, +b: Lbl) -> Bool:
  match a b:
    case D1{+x} D1{+y}:
      Nat.is_eq(x, y)
    case D1{+x} D2{+t, +o}:
      Nat.is_eq(x, (t + o : Nat))
    case D2{+t, +o} D1{+x}:
      Nat.is_eq((t + o : Nat), x)
    case D2{+t, +o} D2{+t2, +o2}:
      Nat.is_eq((t + o : Nat), (t2 + o2 : Nat))
    case D1{+x} DT{+d}:
      Nat.is_eq(x, d)
    case DT{+d} D1{+x}:
      Nat.is_eq(d, x)
    case D2{+t, +o} DT{+d}:
      Nat.is_eq((t + o : Nat), d)
    case DT{+d} D2{+t, +o}:
      Nat.is_eq(d, (t + o : Nat))
    case DT{+d} DT{+d2}:
      Nat.is_eq(d, d2)
