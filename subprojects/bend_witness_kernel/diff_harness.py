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
      ("unicode_oop",  lambda: T.replace_at_witnessed(N(0,0,0,(IRNode(kind=IRNodeKind.SECTION, label="ä", text="", children=()), IRNode(kind=IRNodeKind.SECTION, label="ö", text="", children=()))), (("section","ä"),), N(1,5,0)), ("Written", True)),
    ]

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
    print(f"{len(_cases(T, IRNode, IRNodeKind))-len(fails)}/{len(_cases(T, IRNode, IRNodeKind))} production-side cases match model verdicts")
    return 1 if fails else 0

if __name__ == "__main__":
    sys.exit(main())
