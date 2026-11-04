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

def main() -> Bool:
  kernel.rtag_eq(kernel.result_tag(w1()), kernel.RTAmbiguous{})
  && kernel.rtag_eq(kernel.result_tag(w2()), kernel.RTMissing{})
  && Nat.is_eq(kernel.paths_length(re()), 0n)
  && Nat.is_eq(kernel.paths_length(w4()), 1n)
  && kernel.rtag_eq(kernel.result_tag(w5()), kernel.RTRejected{})
  && kernel.rtag_eq(kernel.result_tag(w6()), kernel.RTWritten{})
