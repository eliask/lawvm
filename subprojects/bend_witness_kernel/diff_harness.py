#!/usr/bin/env python3
"""Differential harness: Nat-keyed Bend witness model vs production tree_ops.

Repo resolution: walks up from this file to the checkout containing
src/lawvm/core/tree_ops.py — no host paths, works wherever the repo lives.
Heavy imports are lazy so gate-routing tests can import this module
hermetically.

Code->label map (declared profile):
  kind code 0 -> "part", 1 -> "section";
  label n < 10 -> str(n);  10 <= n <= 19 -> str(n-10)+"." (ASCII norm
  collisions: model norm(12)=2 mirrors production _norm("2.")="2");
  20 <= n <= 99 -> "s"+str(n);  n >= 100 out of profile (non-ASCII stand-in).
"""
import os
import sys

def _repo_src():
    d = os.path.dirname(os.path.abspath(__file__))
    while True:
        c = os.path.join(d, "src")
        if os.path.isfile(os.path.join(c, "lawvm", "core", "tree_ops.py")):
            return c
        p = os.path.dirname(d)
        if p == d:
            raise SystemExit("cannot locate src/lawvm/core/tree_ops.py above " + __file__)
        d = p

def _load():
    sys.path.insert(0, os.environ.get("LAWVM_SRC", _repo_src()))
    from lawvm.core.ir import IRNode, IRNodeKind
    from lawvm.core import tree_ops as T
    return IRNode, IRNodeKind, T

def _cases(T, IRNode, IRNodeKind):
    def lab(n):
        if n < 10: return str(n)
        if n < 20: return str(n - 10) + "."
        if n < 100: return "s" + str(n)
        raise ValueError("out of profile")
    def kin(k): return "section" if k == 1 else "part"
    def N(k, l, x, kids=()): return IRNode(kind=IRNodeKind(kin(k)), label=lab(l), text=str(x), children=tuple(kids))
    def kid(n): return N(1, n, 0)
    def sib(*ns): return [kid(n) for n in ns]
    def root(kids): return N(0, 0, 0, kids)
    def step(n): return ("section", lab(n))
    return [
      ("same_label",   lambda: T.replace_at_witnessed(root(sib(1,3)), (step(1),), N(1,1,7)), ("Written", False)),
      ("pos_replace",  lambda: T.replace_at_witnessed(root(sib(1,3)), (step(1),), kid(7)), ("Written", True)),
      ("nested_spine", lambda: T.replace_at_witnessed(root([N(1,1,0,(kid(2),)), kid(3)]), (step(1),step(2)), kid(9)), ("Written", True)),
      ("sibling_miss", lambda: T.replace_at_witnessed(root(sib(1,3)), (step(1),step(9)), kid(9)), ("Missing", None)),
      ("norm_collide", lambda: T.replace_at_witnessed(root(sib(2,12)), (step(2),), kid(7)), ("Ambiguous", None)),
      ("remove_parent",lambda: T.remove_at_witnessed(root(sib(1,3)), (step(1),)), ("Written", True)),
      ("insert_after", lambda: T.insert_relative_witnessed(root(sib(1,3)), (), "1", kid(8)), ("Written", True)),
      ("dup_offstep", lambda: T.replace_at_witnessed(root([N(1,1,0,(kid(2),kid(2),kid(9)))]), (step(1),step(9)), kid(7)), ("Written", True)),
      ("unicode_oop",  lambda: T.replace_at_witnessed(N(0,0,0,(IRNode(kind=IRNodeKind.SECTION, label="ä", text="", children=()), IRNode(kind=IRNodeKind.SECTION, label="ö", text="", children=()))), (("section","ä"),), N(1,5,0)), ("Written", True)),
    ]

def _diff_case(T, IRNode, IRNodeKind):
    # Deep changed dup-group: production diff_ir_paths should also report a
    # strict ancestor (the level parent), matching the model's collapse.
    from lawvm.core import mutation_boundary as MB
    def dkid(n): return IRNode(kind=IRNodeKind.SECTION, label="2", text="", children=(IRNode(kind=IRNodeKind.SECTION, label=str(n), text="", children=()),))
    def tree(a):
        inner = IRNode(kind=IRNodeKind.SECTION, label="1", text="", children=(dkid(a), dkid(8)))
        return IRNode(kind=IRNodeKind.PART, label="0", text="", children=(inner,))
    paths = MB.diff_ir_paths(tree(9), tree(7))
    return paths

def _tag_of(fn):
    try:
        r = fn().receipt
        return "Written", not r.divergence_explained
    except Exception as e:
        return {"MissingPathError": "Missing", "AmbiguousLookupError": "Ambiguous"}.get(type(e).__name__, type(e).__name__), None

def main():
    IRNode, IRNodeKind, T = _load()
    fails = []
    for name, fn, want in _cases(T, IRNode, IRNodeKind):
        got = _tag_of(fn)
        ok = got == want
        if not ok: fails.append((name, want, got))
        print(f"{'PASS' if ok else 'FAIL'} {name}: got={got} want={want}")
    try:
        dp = _diff_case(T, IRNode, IRNodeKind)
        anc = ('section', '1') in [tuple(p) for p in dp] or (('section', '1'),) in dp
        deep = any(len(p) > 1 for p in dp)
        ok = anc and not deep
        print(f"{'PASS' if ok else 'FAIL'} dup_deep_ancestor: got={dp}")
        if not ok: fails.append(("dup_deep_ancestor", "ancestor-only", dp))
    except Exception as e:
        print(f"FAIL dup_deep_ancestor: {type(e).__name__}: {e}")
        fails.append(("dup_deep_ancestor", "ancestor-only", repr(e)))
    try:
        # dup_eid_pair: duplicate-keyed children carrying distinct stable
        # ids.  Production's eId pairing needs identity-shared replay
        # state; on hand-built pairs it also emits the ancestor — matching
        # the model's conservative report.  The reorder/positional
        # coarseness vs eId-stable pairing remains a documented limit.
        from lawvm.core import mutation_boundary as MB
        def echild(i, n):
            return IRNode(kind=IRNodeKind.SECTION, label="2", text="", attrs={"id": i},
                          children=(IRNode(kind=IRNodeKind.SECTION, label=str(n), text="", children=()),))
        def etree(n):
            inner = IRNode(kind=IRNodeKind.SECTION, label="1", text="", children=(echild("a", 9), echild("b", n)))
            return IRNode(kind=IRNodeKind.PART, label="0", text="", children=(inner,))
        ep = MB.diff_ir_paths_identity_pruned(etree(9), etree(7))
        anc = any(len(p) <= 1 for p in ep)
        print(f"{'PASS' if anc else 'FAIL'} dup_eid_pair: got={ep} (ancestor; eId pairing needs replay identity)")
        if not anc: fails.append(("dup_eid_pair", "ancestor report", ep))
    except Exception as e:
        print(f"FAIL dup_eid_pair: {type(e).__name__}: {e}")
        fails.append(("dup_eid_pair", "deep eId-paired path", repr(e)))
    # partition_account: production partition_changed_paths — every input
    # changed path lands in covered or unexplained exactly once (content
    # accounting, mirrors partition_member_total/partition_disjoint).
    try:
        from lawvm.core import mutation_boundary as MB
        ps = ((("sec", "1"),), (("sec", "1"),), (("sec", "2"),))
        al = ((("sec", "1"),),)
        part = MB.partition_changed_paths(ps, al)
        cov, un = part.covered_changed_paths, part.unexplained_changed_paths
        ok = (tuple(sorted(cov + un)) == tuple(sorted(ps))
              and all(p in cov or p in un for p in ps)
              and not any(p in cov and p in un for p in cov)
              and len(cov) + len(un) == len(ps)
              and all(cov.count(p) + un.count(p) == ps.count(p) for p in set(ps)))
        print(f"{'PASS' if ok else 'FAIL'} partition_account: cov={cov} un={un}")
        if not ok: fails.append(("partition_account", "exact account", (cov, un)))
    except Exception as e:
        print(f"FAIL partition_account: {type(e).__name__}: {e}")
        fails.append(("partition_account", "exact account", repr(e)))
    n = len(_cases(T, IRNode, IRNodeKind)) + 3
    print(f"{n-len(fails)}/{n} production-side cases match model verdicts")
    return 1 if fails else 0

if __name__ == "__main__":
    sys.exit(main())
