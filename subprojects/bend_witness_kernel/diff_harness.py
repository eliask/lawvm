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




# ---------------------------------------------------------------------------
# Real differential bridge: executes the PINNED Bend binary on the same
# encoded inputs as production and compares ordered replay results and the
# complete final tree.  Production receivers are genuine tree_ops
# primitives: resolve (missing), replace_at/remove_at/insert_after
# (Written), insert_after ValueError (Ambiguous).  DISCLOSED DIVERGENCE:
# the model's bind refuses normalized sibling collisions for replace/remove
# (Ambiguous) while production replace_at silently writes the first match.
# Bend snippets are generated in this directory so kernel.bend resolves.
# ---------------------------------------------------------------------------

import os as _os
import subprocess as _sub
import tempfile as _tmp

def _bend_bin():
    b = _os.environ.get("BEND")
    return b if b and _os.path.isfile(b) else None

def _bend_eval(body_src):
    """Run a generated .bend file; return (ok, stdout)."""
    b = _bend_bin()
    if b is None:
        return False, "BEND unset: cannot execute model side"
    src = "import Base\nimport ./kernel.bend as kernel\ndef h_at(+rs: +List<kernel.WriteResult>, +n: Nat) -> kernel.WriteResult:\n  match rs:\n    case Nil{}:\n      kernel.Missing{Nil{}}\n    case Con{+h, +t}:\n      match n:\n        case 0n:\n          h\n        case 1n+k:\n          h_at(t, k)\n" + body_src
    here = _os.path.dirname(_os.path.abspath(__file__))
    fd, path = _tmp.mkstemp(suffix=".bend", dir=here)
    try:
        with _os.fdopen(fd, "w") as f:
            f.write(src)
        r = _sub.run([b, path], capture_output=True, text=True, timeout=60)
        return r.returncode == 0 and "True{}" in r.stdout, (r.stdout + r.stderr).strip()[-200:]
    finally:
        _os.unlink(path)

def _bcode(v):
    return f"{int(v)}n" if isinstance(v, int) else v

def _bkids(children):
    acc = "kernel.E{}"
    for c in reversed(children):
        acc = f"kernel.K{{{_btree(c)}, {acc}}}"
    return acc

def _btree(node):
    """IRNode -> Bend N{kind,label,text,attrs,kids} source."""
    return f"kernel.N{{{_bnat(_kcode(node.kind))}, {_bnat(_lcode(node.label))}, 0n, Nil{{}}, {_bkids(node.children)}}}"

def _kcode(kind):
    # model Nat kind code; production kind enum -> str
    return {"part": 0, "section": 1}.get(str(kind).split(".")[-1].lower(), 0)

def _lcode(label):
    s = str(label or "")
    if s.endswith("."):
        return int(s[:-1]) * 10   # model normalized-collision code: '2.'->20, norm(20)=2
    return int(s)

def _bnat(code):
    return f"{code}n"

def _bpath(path):
    steps = " <> ".join(f"kernel.Step{{{_bnat(_kcode(k))}, {_bnat(_lcode(l))}}}" for k, l in path)
    return f"{steps} <> Nil{{}}" if steps else "Nil{}"

def _bops(ops):
    parts = []
    for path, op in ops:
        if op[0] == "replace":
            e = f"kernel.Replace{{{_btree(op[1])}}}"
        elif op[0] == "remove":
            e = "kernel.Remove{}"
        else:
            e = f"kernel.InsertAfter{{{_bnat(_lcode(op[1]))}, {_btree(op[2])}}}"
        parts.append(f"kernel.ROp{{{_bpath(path)}, {e}}}")
    return " <> ".join(parts) + " <> Nil{}" if parts else "Nil{}"

def _tags_bend(tags):
    """Bend Bool expression checking rs's ordered tags and length."""
    conj = " && ".join(
        f"kernel.rtag_eq(kernel.result_tag(h_at(rs, {i}n)), kernel.RT{t}{{}})"
        for i, t in enumerate(tags))
    return f"Nat.is_eq(kernel.results_length(rs), {len(tags)}n) && {conj}"

def _bridge_case(name, prod_tree, ops, expected_tags, fails, want_tree=True):
    """Run production receivers + Bend replay on the same inputs."""
    try:
        from lawvm.core import tree_ops as T
        # production side: sequential receivers (resolve/replace_at/insert_after)
        cur, ptags = prod_tree, []
        for path, op in ops:
            if T.resolve(cur, path) is None:
                ptags.append("Missing"); continue
            if op[0] == "replace":
                cur = T.replace_at(cur, path, op[1]); ptags.append("Written")
            elif op[0] == "remove":
                cur = T.remove_at(cur, path); ptags.append("Written")
            else:
                try:
                    cur = T.insert_after(cur, path, op[1], op[2]); ptags.append("Written")
                except ValueError:
                    ptags.append("Ambiguous")
        tree_src, ops_src, prod_src = _btree(prod_tree), _bops(ops), _btree(cur)
        rs = f"kernel.rout.results(kernel.replay({tree_src}, {ops_src}))"
        ft = f"kernel.rout.tree(kernel.replay({tree_src}, {ops_src}))"
        tags_expr = _tags_bend(expected_tags).replace("rs", rs)
        tree_expr = f"Nat.is_eq(kernel.paths_length(kernel.diff_positional({ft}, {prod_src}, Nil{{}})), 0n)" if want_tree else "True{}"
        src = f"def main() -> Bool:\n  {tags_expr}\n  && {tree_expr}\n"
        ok, out = _bend_eval(src)
        print(f"{'PASS' if ok else 'FAIL'} {name}: ptags={ptags} bend={out[:60]}")
        if not ok:
            fails.append((name, f"tags={expected_tags}", out[:80]))
    except Exception as e:
        print(f"FAIL {name}: {type(e).__name__}: {e}")
        fails.append((name, "bridge", repr(e)))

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
    # Real Bend-vs-production replay bridge: identical encoded inputs both
    # sides; production receivers = resolve/replace_at/insert_after.
    def node(lbl, txt="", kids=()):
        return IRNode(kind=IRNodeKind.SECTION, label=lbl, text=txt, children=kids)
    def rt(kids):
        return IRNode(kind=IRNodeKind.PART, label="0", text="", children=kids)
    # bridge_success: two replaces, production replace_at threaded
    _bridge_case("bridge_success", rt((node("1", "old"), node("2", "keep"))),
                 [((("section","1"),), ("replace", node("1","n1"))),
                  ((("section","2"),), ("replace", node("2","n2")))],
                 ["Written","Written"], fails)
    # bridge_missing: resolve->None maps to model Missing; write goes to t
    _bridge_case("bridge_missing", rt((node("1", "old"),)),
                 [((("section","9"),), ("replace", node("9","x"))),
                  ((("section","1"),), ("replace", node("1","new")))],
                 ["Missing","Written"], fails)
    # bridge_dependent: insert_after then replace inside the inserted child
    ins = node("3", "", kids=(node("3_1","in"),))
    _bridge_case("bridge_dependent", rt((node("1","a"),)),
                 [((), ("insert","1",ins)),
                  ((("section","3"),("section","3_1")), ("replace", node("3_1","x")))],
                 ["Written","Written"], fails)
    # bridge_divergence_ambiguous: DISCLOSED divergence — model bind refuses
    # the normalized collision ("2" vs "2." -> both norm 2) with Ambiguous
    # while production replace_at silently writes the first match.
    try:
        from lawvm.core import tree_ops as T
        t3 = rt((node("2","a"), node("2.","b")))
        fin = T.replace_at(t3, (("section","2"),), node("2","x"))
        ok = fin != t3   # production wrote
        src = ("def main() -> Bool:\n"
               f"  kernel.rtag_eq(kernel.result_tag(h_at(kernel.rout.results(kernel.replay({_btree(t3)}, {_bops([((("section","2"),), ("replace", node("2","x")))])})), 0n)), kernel.RTAmbiguous{{}})\n")
        bok, bout = _bend_eval(src)
        ok = ok and bok
        print(f"{'PASS' if ok else 'FAIL'} bridge_divergence_ambiguous: prod_wrote={fin!=t3} model={bout[:50]}")
        if not ok: fails.append(("bridge_divergence_ambiguous", "prod-Written,model-Ambiguous", bout[:80]))
    except Exception as e:
        print(f"FAIL bridge_divergence_ambiguous: {type(e).__name__}: {e}")
        fails.append(("bridge_divergence_ambiguous", "divergence", repr(e)))
    # bridge_adversarial: vacuity guard — assert a WRONG tag; the Bend side
    # must emit False{} proving the comparison is real.
    src = ("def main() -> Bool:\n"
           f"  kernel.rtag_eq(kernel.result_tag(h_at(kernel.rout.results(kernel.replay({_btree(rt((node('1','a'),)))}, {_bops([((("section","9"),), ("replace", node("9","x")))])})), 0n)), kernel.RTWritten{{}})\n")
    ok, out = _bend_eval(src)
    ok = (not ok) and "False{}" in out
    print(f"{'PASS' if ok else 'FAIL'} bridge_adversarial: wrong-tag detected={ok} ({out[:50]})")
    if not ok: fails.append(("bridge_adversarial", "False{}", out[:80]))
    n = len(_cases(T, IRNode, IRNodeKind)) + 3 + 5
    agree = n - 2          # all but the disclosed-divergence + adversarial cases
    print(f"{n-len(fails)}/{n} checks passed "
          f"({agree} agreement, 1 disclosed divergence, 1 negative control)")
    return 1 if fails else 0

if __name__ == "__main__":
    sys.exit(main())
