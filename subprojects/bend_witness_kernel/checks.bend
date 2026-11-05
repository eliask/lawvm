import Base
import ./kernel.bend as kernel

# Distinguishing witnesses (Nat codes; kind 1="section").
# L 2/20: raw labels distinct, norm-colliding — the model's Ambiguous
# path (production's ASCII "2"/"2." equivalent; Unicode labels are
# out-of-profile per README rejected-input profile).

def L(n: Nat) -> kernel.Step:
  kernel.Step{1n, n}

def kid(n: Nat) -> kernel.Tree:
  kernel.N{1n, n, 0n, Nil{}, kernel.E{}}

def sib(a: Nat, b: Nat) -> kernel.Tree:
  kernel.K{kid(a), kernel.K{kid(b), kernel.E{}}}

def root(ks: kernel.Tree) -> kernel.Tree:
  kernel.N{0n, 0n, 0n, Nil{}, ks}

# W1 collide: siblings 2 and 20 both normalize to 2 -> Ambiguous
def w1() -> kernel.WriteResult:
  kernel.apply_edit(root(sib(2n, 20n)), L(2n) <> Nil{}, kernel.Replace{kid(7n)})

# W2 nested spine: sec/1 -> sec/2 deep replace at depth 2
def deep(ks: kernel.Tree) -> kernel.Tree:
  kernel.N{1n, 1n, 0n, Nil{}, ks}

def w2() -> kernel.WriteResult:
  kernel.apply_edit(root(sib(1n, 3n)), L(1n) <> L(9n) <> Nil{}, kernel.Replace{kid(7n)})

# W3 positional reorder (out-of-profile demonstration): reordering
# identical-key siblings emits the parent path — the coarse positional
# answer; production's eId-stable pairing emits less.  diff directly.
def re() -> +List<kernel.Path()>:
  kernel.diff(root(sib(1n, 2n)), root(sib(1n, 2n)))

def w4() -> +List<kernel.Path()>:
  kernel.diff(root(sib(1n, 2n)), root(kernel.N{0n,0n,0n,Nil{}, kernel.K{kid(2n), kernel.K{kid(1n), kernel.E{}}}}))

# W5 out-of-profile: label code 150 (stands for a non-ASCII label like a-umlaut)
# is rejected by the enforced seam, not silently modeled.
def w5() -> kernel.WriteResult:
  kernel.apply_guarded(root(sib(150n, 3n)), L(150n) <> Nil{}, kernel.Replace{kid(7n)})

# W6 same tree in profile form (codes < 100) writes normally.
def w6() -> kernel.WriteResult:
  kernel.apply_guarded(root(sib(5n, 3n)), L(5n) <> Nil{}, kernel.Replace{kid(7n)})

# W7 cone-only domain: siblings 2/2 RAW-duplicate but off the spine step —
# unique_walk([L1,L9]) holds, nodup_spine FAILS (strict laws inapplicable),
# the cone law covers it.  The key-changing write collapses to base=[L1]
# which equals boundary path_parent(spine).
def dupkids() -> kernel.Tree:
  kernel.K{kid(2n), kernel.K{kid(2n), kernel.K{kid(9n), kernel.E{}}}}

def dtree() -> kernel.Tree:
  root(kernel.K{kernel.N{1n, 1n, 0n, Nil{}, dupkids()}, kernel.E{}})

def dspine() -> kernel.Path():
  L(1n) <> L(9n) <> Nil{}

def w7() -> +List<kernel.Path()>:
  kernel.diff(dtree(), kernel.ws(dtree(), dspine(), kernel.Replace{kid(7n)}))

# W8 norm-colliding siblings 2/12 are NOT duplicates for the diff (dup is
# raw-key); replacing raw-2's key emits the root base [] — boundary-equal
# (path_parent([L2]) = []), an or-comparable path.
def w8() -> +List<kernel.Path()>:
  kernel.diff(root(sib(2n, 12n)), kernel.ws(root(sib(2n, 12n)), L(2n) <> Nil{}, kernel.Replace{kid(7n)}))

# W9 strict-ancestor emission (the or_left disjunct, exercised on a
# non-ws pair — under unique_walk a ws write cannot change a dup group,
# so this case demonstrates the mechanism on a hand-built before/after):
# two RAW-identical label-2 siblings at level 2; the first's subtree
# changed -> the dup group differs -> the diff collapses to base [L1],
# a STRICT ancestor of any boundary rooted deeper (e.g. [L1,L2]).
def dkid(n: Nat) -> kernel.Tree:
  kernel.N{1n, 2n, 0n, Nil{}, kernel.K{kid(n), kernel.E{}}}

def dpa() -> kernel.Tree:
  root(kernel.K{kernel.N{1n, 1n, 0n, Nil{}, kernel.K{dkid(9n), kernel.K{dkid(8n), kernel.E{}}}}, kernel.E{}})
def dpb() -> kernel.Tree:
  root(kernel.K{kernel.N{1n, 1n, 0n, Nil{}, kernel.K{dkid(7n), kernel.K{dkid(8n), kernel.E{}}}}, kernel.E{}})
def w9() -> +List<kernel.Path()>:
  kernel.diff(dpa(), dpb())

# W10 exact-vs-conservative on the w9 dup pair: the conservative diff
# emits ancestor [L1]; the exact positional report descends into the changed
# dup group and emits [L1,L2] — a strict extension of the ancestor.
def w10() -> +List<kernel.Path()>:
  kernel.diff_pos(dpa(), dpb())

# W11 insert positional report: inserting kid7 after label-9 inside
# child L1 changes that level's key sequence -> positional report emits
# the level base [L1] (== the declared insert boundary).
def ins_t() -> kernel.Tree:
  root(kernel.K{kernel.N{1n, 1n, 0n, Nil{}, kernel.K{kid(9n), kernel.K{kid(3n), kernel.E{}}}}, kernel.E{}})

def w11() -> +List<kernel.Path()>:
  kernel.diff_pos(ins_t(), kernel.ws(ins_t(), L(1n) <> Nil{}, kernel.InsertAfter{9n, kid(7n)}))

# W12 reorder positional report: a pure sibling reorder changes the key
# SEQUENCE, so the positional report collapses to the root base [] —
# production eId-stable pairing would emit nothing for eId-preserved
# moves; the model report is coarser by design (documented limit).
def swap_t() -> kernel.Tree:
  root(kernel.K{kid(2n), kernel.K{kid(1n), kernel.E{}}})

def w12() -> +List<kernel.Path()>:
  kernel.diff_pos(root(sib(1n, 2n)), swap_t())

# Adversarial partition-conservation witnesses (member_total/disjoint):
# duplicate input path, omitted allowed-prefix, reordered input,
# misclassified path — every element lands in exactly one bucket.
def w13() -> kernel.PathPair:
  kernel.partition((L(1n) <> Nil{}) <> (L(1n) <> Nil{}) <> (L(2n) <> Nil{}) <> Nil{}, (L(1n) <> Nil{}) <> Nil{})  # dup P, Q uncovered

def w13ok() -> Bool:
  Bool.and(kernel.mem_path(L(1n) <> Nil{}, kernel.ppart.cov(w13())),
  Bool.and(Bool.not(kernel.mem_path(L(1n) <> Nil{}, kernel.ppart.un(w13()))),
  Bool.and(kernel.mem_path(L(2n) <> Nil{}, kernel.ppart.un(w13())),
  Bool.and(Bool.not(kernel.mem_path(L(2n) <> Nil{}, kernel.ppart.cov(w13()))),
           Bool.not(kernel.mem_path(L(3n) <> Nil{}, kernel.ppart.cov(w13())))))))


# w14: multiplicity accounting — duplicate input [P,P,Q] partitioned under
# allowed {P}: cov=[P,P] (count P==2), un=[Q] (count P==0, Q==1).
def w14() -> kernel.PathPair:
  kernel.partition((L(1n) <> Nil{}) <> (L(1n) <> Nil{}) <> (L(2n) <> Nil{}) <> Nil{}, (L(1n) <> Nil{}) <> Nil{})

def w14ok() -> Bool:
  Nat.is_eq(kernel.count_path(L(1n) <> Nil{}, kernel.ppart.cov(w14())), 2n)
  && Nat.is_eq(kernel.count_path(L(1n) <> Nil{}, kernel.ppart.un(w14())), 0n)
  && Nat.is_eq(kernel.count_path(L(2n) <> Nil{}, kernel.ppart.un(w14())), 1n)
  && Nat.is_eq(kernel.count_path(L(2n) <> Nil{}, kernel.ppart.cov(w14())), 0n)


# w15: content-sensitive transition/history — 2-op replay: a write under a
# unique spine (Written) then a write under a missing path (Missing).
# Asserts emitted result tags/length and final-tree content equality
# (empty positional diff between replay tree and independent rfinal).
def w15t() -> kernel.Tree:
  root(sib(9n, 12n))

def w15ops() -> +List<kernel.ROp>:
  kernel.ROp{L(9n) <> Nil{}, kernel.Replace{kid(7n)}} <>
  kernel.ROp{L(8n) <> Nil{}, kernel.Replace{kid(5n)}} <> Nil{}

def w15replay() -> kernel.ReplayOut:
  kernel.replay(w15t(), w15ops())

def w15tags(+rs: +List<kernel.WriteResult>) -> Bool:
  match rs:
    case Nil{}:
      False{}
    case Con{+a, +rest}:
      match rest:
        case Nil{}:
          False{}
        case Con{+b, +rest2}:
          kernel.rtag_eq(kernel.result_tag(a), kernel.RTWritten{})
          && kernel.rtag_eq(kernel.result_tag(b), kernel.RTMissing{})

def w15ok() -> Bool:
  Nat.is_eq(kernel.results_length(kernel.rout.results(w15replay())), 2n)
  && w15tags(kernel.rout.results(w15replay()))
  && Nat.is_eq(kernel.paths_length(kernel.diff_positional(kernel.rout.tree(w15replay()), kernel.rfinal(w15ops(), w15t()), Nil{})), 0n)

def main() -> Bool:
  kernel.rtag_eq(kernel.result_tag(w1()), kernel.RTAmbiguous{})
  && kernel.rtag_eq(kernel.result_tag(w2()), kernel.RTMissing{})
  && Nat.is_eq(kernel.paths_length(re()), 0n)
  && Nat.is_eq(kernel.paths_length(w4()), 1n)
  && kernel.rtag_eq(kernel.result_tag(w5()), kernel.RTRejected{})
  && kernel.rtag_eq(kernel.result_tag(w6()), kernel.RTWritten{})
  && kernel.unique_walk(dtree(), dspine())
  && Bool.not(kernel.nodup_spine(dtree(), dspine()))
  && kernel.mem_path(L(1n) <> Nil{}, w7())
  && kernel.unique_walk(root(sib(2n, 12n)), L(2n) <> Nil{})
  && kernel.nodup_spine(root(sib(2n, 12n)), L(2n) <> Nil{})
  && kernel.mem_path(Nil{}, w8())
  && kernel.mem_path(L(1n) <> Nil{}, w9())
  && kernel.is_prefix(L(1n) <> Nil{}, L(1n) <> L(2n) <> Nil{})
  && Bool.not(kernel.is_prefix(L(1n) <> L(2n) <> Nil{}, L(1n) <> Nil{}))
  && kernel.mem_path(L(1n) <> L(2n) <> Nil{}, w10())
  && Bool.not(kernel.mem_path(L(1n) <> Nil{}, w10()))
  && w13ok()
  && w14ok()
  && w15ok()
  && kernel.mem_path(L(1n) <> Nil{}, w11())
  && kernel.mem_path(Nil{}, w12())
  && Nat.is_eq(kernel.enc(kernel.D1{2n}), 2n)
  && Nat.is_eq(kernel.enc(kernel.D2{2n, 0n}), 20n)
  && Nat.is_eq(kernel.enc(kernel.DT{2n}), 20n)
  && kernel.enc_class_eq(kernel.D1{2n}, kernel.D2{0n, 2n})
  && kernel.enc_class_eq(kernel.D2{2n, 0n}, kernel.DT{2n})
  && kernel.norm_class_eq(kernel.D2{2n, 3n}, kernel.D1{5n})
  && kernel.norm_class_eq(kernel.DT{2n}, kernel.D1{2n})
  && Bool.not(kernel.enc_class_eq(kernel.D1{2n}, kernel.D2{1n, 2n}))
  && Bool.not(kernel.lbl_ok(kernel.D2{1n, 10n}))
  && Bool.not(kernel.enc_class_eq(kernel.D2{2n, 3n}, kernel.DT{2n}))

