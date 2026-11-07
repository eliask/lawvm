#!/usr/bin/env python3
"""Differential harness: Nat-keyed Bend witness model vs production tree_ops.

Repo resolution: walks up from this file to the checkout containing
src/lawvm/core/tree_ops.py — no host paths, works wherever the repo lives.
Heavy imports are lazy so gate-routing tests can import this module
hermetically.

Code->label map (declared profile — the Lbl plane of kernel.bend):
  kind code 0 -> "part", 1 -> "section";
  label n < 10  -> str(n)               D1{d}   enc=d    nl=d
        10 <= n <= 19 -> str(n-10)+"."  DT{d}   enc=10d  nl=d
        20 <= n <= 119 -> str(n-20).zfill(2)
                                        D2{t,o} enc=10t+o nl=t+o
        n >= 120 out of profile.
  Every label above encodes through _lcode; the earlier "s"+n stand-in was
  dead domain (_lcode could not parse it) and is removed.  The proved
  classes: enc_class_eq == Nat.is_eq of enc codes (leading-zero and
  trailing-zero-vs-dot conflations production _norm distinguishes);
  norm_class_eq == equal digit sums (strictly coarser than _norm).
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
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.environ.get("LAWVM_SRC", _repo_src()))
    from lawvm.core.ir import IRNode, IRNodeKind
    from lawvm.core import tree_ops as T
    return IRNode, IRNodeKind, T

def _cases(T, IRNode, IRNodeKind):
    def lab(n):
        if n < 10: return str(n)
        if n < 20: return str(n - 10) + "."
        if n < 120: return str(n - 20).zfill(2)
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
    src = "import Base\nimport ./kernel.bend as kernel\nimport ./seam.bend as seam\nimport ./query.bend as query\nimport ./temporal.bend as tm\nimport ./legal_state.bend as ls\nimport ./cut.bend as cut\nimport ./rail.bend as rl\nimport ./sorted_insert.bend as si\nimport ./lineage.bend as lin\nimport ./bucket.bend as bk\nimport ./frame.bend as fr\ndef h_at(+rs: +List<kernel.WriteResult>, +n: Nat) -> kernel.WriteResult:\n  match rs:\n    case Nil{}:\n      kernel.Missing{Nil{}}\n    case Con{+h, +t}:\n      match n:\n        case 0n:\n          h\n        case 1n+k:\n          h_at(t, k)\ndef beq(+a: Bool, +b: Bool) -> Bool:\n  (a && b) || (Bool.not(a) && Bool.not(b))\ndef chk2(+xs: +List<kernel.Lbl>, +ys: +List<kernel.Lbl>, +e1: +List<Bool>, +e2: +List<Bool>) -> Bool:\n  match xs ys e1 e2:\n    case Con{+x, +xt} Con{+y, +yt} Con{+a, +at} Con{+b, +bt}:\n      beq(kernel.enc_class_eq(x, y), a) && beq(kernel.norm_class_eq(x, y), b) && chk2(xt, yt, at, bt)\n    case _ _ _ _:\n      True{}\ndef chkR(+xs: +List<kernel.Tree>, +os: +List<kernel.ROp>, +et: +List<kernel.RTag>, +ef: +List<kernel.Tree>, +ek: +List<Bool>) -> Bool:\n  match xs os et ef ek:\n    case Con{+x, +xt} Con{+o, +ot} Con{+e, +et2} Con{+f, +ft} Con{+k, +kt}:\n      kernel.rtag_eq(kernel.result_tag(h_at(kernel.rout.results(kernel.replay(x, o <> Nil{})), 0n)), e) && (Bool.not(k) || Nat.is_eq(kernel.paths_length(kernel.diff_positional(kernel.rout.tree(kernel.replay(x, o <> Nil{})), f, Nil{})), 0n)) && chkR(xt, ot, et2, ft, kt)\n    case _ _ _ _ _:\n      True{}\n" + body_src
    here = _os.path.dirname(_os.path.abspath(__file__))
    fd, path = _tmp.mkstemp(suffix=".bend", dir=here)
    try:
        with _os.fdopen(fd, "w") as f:
            f.write(src)
        from sandbox import bend_argv
        r = _sub.run(bend_argv(b, [path]), capture_output=True, text=True, timeout=600)
        return r.returncode == 0 and "True{}" in r.stdout, (r.stdout + r.stderr).strip()
    finally:
        _os.unlink(path)

def _bcode(v):
    return f"{int(v)}n" if isinstance(v, int) else v

def _bkids(children):
    acc = "kernel.E{}"
    for c in reversed(children):
        acc = f"kernel.K{{{_btree(c)}, {acc}}}"
    return acc

# Text / attribute codebooks: each distinct production string gets one Nat
# code (0 = ""), so equal codes <=> equal strings within one harness run.
_STR_CODES = {"": 0}

def _scode(text):
    if not isinstance(text, str):
        raise ValueError(f"out of profile: non-string text/attr value {text!r}")
    return _STR_CODES.setdefault(text, len(_STR_CODES))

def _battrs(attrs):
    """Production attrs mapping -> the model's sorted Attr assoc list."""
    items = sorted((_scode(k), _scode(v)) for k, v in dict(attrs or {}).items())
    acc = "Nil{}"
    for k, v in reversed(items):
        acc = f"kernel.Attr{{{k}n, {v}n}} <> {acc}"
    return acc

def _btree(node):
    """IRNode -> Bend N{kind,label,text,attrs,kids} source (text and string
    attrs encoded through the codebook, not dropped)."""
    return (f"kernel.N{{{_bnat(_kcode(node.kind))}, {_bnat(_lcode(node.label))}, "
            f"{_bnat(_scode(node.text or ''))}, {_battrs(node.attrs)}, {_bkids(node.children)}}}")

_KIND_CODES = {"part": 0, "section": 1, "body": 2, "chapter": 3, "subsection": 4}

def _kcode(kind):
    # model Nat kind code; production kind enum -> str.  Unknown kinds are
    # out of profile (fail loud, never conflated onto code 0).
    k = str(kind).split(".")[-1].lower()
    if k not in _KIND_CODES:
        raise ValueError(f"out of profile: kind {kind!r}")
    return _KIND_CODES[k]

def _lcode_numeric(label):
    """Superseded numeric encoding ('2.'->20, '23'->23), kept ONLY for the Lbl
    plane check, which characterizes that encoding (digit-sum coarseness)."""
    s = str(label or "")
    if s.endswith("."):
        return int(s[:-1]) * 10
    return int(s)

# Exact label plane.  kernel.norm(10a+b) = a+b on codes < 100 (the profile
# bound).  Each production normalized class (tree_ops.normalized_label_key)
# gets a class index k in 0..18; each distinct raw label in that class gets a
# distinct code whose kernel.norm is k.  So within one harness run:
#   raw codes equal  <=> raw labels equal          (production raw key)
#   norm codes equal <=> production _norm equal    (production match key)
# Exceeding a class's capacity, or more than 19 classes, fails loud.
_LBL_CLASS = {"": 0}
_LBL_CODE = {}

def _class_codes(k):
    return [10 * (k - b) + b for b in range(10) if 0 <= k - b <= 9]

def _lcode(label):
    from lawvm.core.tree_ops import normalized_label_key
    raw = str(label or "")
    if raw in _LBL_CODE:
        return _LBL_CODE[raw]
    cls = normalized_label_key(raw)
    if cls not in _LBL_CLASS:
        if len(_LBL_CLASS) > 18:
            raise ValueError(f"out of profile: more than 19 normalized label classes ({raw!r})")
        _LBL_CLASS[cls] = len(_LBL_CLASS)
    k = _LBL_CLASS[cls]
    used = {c for r, c in _LBL_CODE.items() if _LBL_CLASS[normalized_label_key(r)] == k}
    free = [c for c in _class_codes(k) if c not in used]
    if not free:
        raise ValueError(f"out of profile: normalized class {cls!r} has no free code for {raw!r}")
    _LBL_CODE[raw] = free[0]
    return free[0]

def _bnat(code):
    return f"{code}n"

def _lbl_domain():
    """Every label the declared Lbl plane encodes (10 + 10 + 100 = 120)."""
    return ([str(d) for d in range(10)]
            + [str(d) + "." for d in range(10)]
            + [str(n).zfill(2) for n in range(100)])

def _blbl(s):
    """Emit the kernel.Lbl source term for a domain label."""
    if s.endswith("."):
        return f"kernel.DT{{{_bnat(int(s[:-1]))}}}"
    if len(s) == 1:
        return f"kernel.D1{{{_bnat(int(s))}}}"
    return f"kernel.D2{{{_bnat(int(s[0]))}, {_bnat(int(s[1]))}}}"

def _dsum(s):
    """Model-side nl(l): the digit-sum value the model normalizes to."""
    if s.endswith("."):
        return int(s[:-1])
    if len(s) == 1:
        return int(s)
    return int(s[0]) + int(s[1])

def _blst(v):
    return " <> ".join(v) + " <> Nil{}"

def _lbl_plane_check(T, fails):
    """Bounded-exhaustive same-input check over the whole declared Lbl
    domain (120 labels x 120 = 14400 pairs): Bend's enc_class_eq must
    agree pointwise with _lcode equality, and norm_class_eq must agree
    pointwise with the digit-sum relation.  Production _norm is strictly
    finer than both; the pair counts below MEASURE that partition —
    they are disclosed, not asserted."""
    dom = _lbl_domain()
    xs, ys, e1, e2 = [], [], [], []
    for a in dom:
        for b in dom:
            xs.append(_blbl(a)); ys.append(_blbl(b))
            e1.append("True{}" if _lcode_numeric(a) == _lcode_numeric(b) else "False{}")
            e2.append("True{}" if _dsum(a) == _dsum(b) else "False{}")
    # bounded batches: Bend's machine stack overflows on a single 14400-deep
    # chk2 recursion, so the full domain is covered in slices.
    step, calls = 600, []
    for i in range(0, len(xs), step):
        calls.append(f"chk2({_blst(xs[i:i+step])}, {_blst(ys[i:i+step])}, "
                     f"{_blst(e1[i:i+step])}, {_blst(e2[i:i+step])})")
    src = "def main() -> Bool:\n  " + " &&\n  ".join(calls) + "\n"
    ok, out = _bend_eval(src)
    norm = T._norm
    coarser = sum(1 for a in dom for b in dom
                  if _dsum(a) == _dsum(b) and norm(a) != norm(b))
    blind = sum(1 for a in dom for b in dom
                if _lcode_numeric(a) == _lcode_numeric(b) and norm(a) != norm(b))
    print(f"{'PASS' if ok else 'FAIL'} lbl_plane_exhaustive: 14400 pairs — "
          f"enc/norm classes agree pointwise; model coarser than prod _norm "
          f"on {coarser} pairs, encoding-blind on {blind} ({out[:30]})")
    if not ok:
        fails.append(("lbl_plane_exhaustive", "True{}", out[:80]))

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


def _mnorm(code):
    """Model norm on Nat codes: n - 9*(n//10) (digit-sum on 2-digit codes)."""
    return code - 9 * (code // 10)

def _model_bind(node, path):
    """Python emulation of kernel bind over IRNode: exact res_walk +
    collide semantics.  Returns "Bound"|"Missing"|"Ambiguous" + node."""
    cur = node
    for i, (skind, slab) in enumerate(path):
        sk, sl = _kcode(skind), _lcode(slab)
        kids = list(getattr(cur, "children", ()))
        nm = [k for k in kids
              if _kcode(k.kind) == sk and _mnorm(_lcode(k.label)) == _mnorm(sl)]
        if len(set(_lcode(k.label) for k in nm)) > 1:
            return "Ambiguous", None
        # first norm-match whose rest resolves (res_walk first-with-rest);
        # a deeper Ambiguous is a definite answer and propagates rather
        # than falling through to the next candidate.
        rest = path[i + 1:]
        for k in nm:
            if not rest:
                return "Bound", k
            tag, n = _model_bind(k, rest)
            if tag != "Missing":
                return tag, n
        return "Missing", None
    return "Bound", cur

def _model_pred(node_, path, op):
    """Predicted model tag for one (tree,path,op): bind outcome -> tag.
    Remove at the empty spine has no parent to remove from: the model
    reports Missing (verified against kernel.replay)."""
    tag, _ = _model_bind(node_, path)
    if tag != "Bound":
        return tag                # Missing | Ambiguous
    if op[0] == "remove" and not path:
        return "Missing"
    if op[0] == "insert":
        # Model resolves path ++ [anchor] under an exactly-one rule
        # (verified against kernel.replay): zero or >=2 kids matching
        # (kind_of(content), norm(anchor)) -> Ambiguous, else Written.
        tag2, bn = _model_bind(node_, path)
        if bn is None:
            return tag2
        ac = _mnorm(_lcode(op[1]))
        n = sum(1 for k in getattr(bn, "children", ())
                if _kcode(k.kind) == _kcode(op[2].kind)
                and _mnorm(_lcode(k.label)) == ac)
        return "Written" if n == 1 else "Ambiguous"
    return "Written"

def _replay_profile_check(IRNode, IRNodeKind, T, node, rt, fails):
    """Bounded-exhaustive replay correspondence over a declared profile:
    sibling-label domain x path-depth x op.  Each case asserts the Bend
    replay tag == Python emulation of the kernel bind rules (exact
    res_walk + normalized-collision refusal), and, where production
    agrees, equality of the final tree via diff_positional.  Divergence
    classes are measured and reported, not smoothed over."""
    labels = ["1", "2", "2.", "3", "5", "23"]
    trees = [rt((node(a), node(b))) for a in labels for b in labels]
    trees += [rt((node("2"), node("2."), node("5"))),
              rt((node("2"), node("5"), node("23")))]
    nested = [rt((node("1", "", (node(c),)), node("4"))) for c in ["2", "2.", "23"]]
    trees += nested
    ops = [("replace", node("7")), ("remove",)] + [
        ("insert", a, node("8")) for a in ["1", "2", "2.", "9"]]
    xs, os_, et, ef, ek = [], [], [], [], []
    cls = {"agree": 0, "diverge": 0}
    for t in trees:
        paths = [()] + [(("section", l),) for l in labels]
        if t in nested:
            paths += [(("section", "1"), ("section", l)) for l in labels]
        for path in paths:
            for op in ops:
                # production sequential outcome; exceptions are their own
                # disclosed class (production refuses where model answers).
                try:
                    tgt = T.resolve(t, path)
                    if tgt is None:
                        ptag, fin = "Missing", t
                    elif op[0] == "replace":
                        ptag, fin = "Written", T.replace_at(t, path, op[1])
                    elif op[0] == "insert":
                        try:
                            ptag, fin = "Written", T.insert_after(t, path, op[1], op[2])
                        except ValueError:
                            ptag, fin = "Ambiguous", t
                    else:
                        ptag, fin = "Written", T.remove_at(t, path)
                except Exception:
                    ptag, fin = "Exception", t
                mtag = _model_pred(t, path, op)
                # For inserts: the model anchors after the first kid
                # matching (kind_of(content), norm(anchor)) via
                # ws.insert_scan; production anchors by its own key rule
                # and refuses multi-candidates.  Final-tree equality is
                # only asserted when the model anchor match is unique;
                # otherwise same-tag different-shape is a measured class.
                if (mtag, ptag) == ("Written", "Written") and path:
                    # Within the decodable label domain, a unique
                    # production _match_label hit implies a unique model
                    # norm-match at the same index — so insert final-tree
                    # shape IS asserted here.  A failure would be a real
                    # positional divergence, surfaced by chkR=False.
                    cls["agree"] += 1; chk_tree = True; fenc = _btree(fin)
                elif mtag == ptag:
                    cls["agree"] += 1; chk_tree = False; fenc = _btree(t)
                else:
                    cls["diverge"] += 1; chk_tree = False; fenc = _btree(t)
                xs.append(_btree(t))
                os_.append(_bops([(path, op)]).removesuffix(" <> Nil{}"))
                et.append(f"kernel.RT{mtag}{{}}")
                ef.append(fenc)
                ek.append("True{}" if chk_tree else "False{}")
    calls = []
    step = 500
    for i in range(0, len(xs), step):
        calls.append(f"chkR({_blst(xs[i:i+step])}, {_blst(os_[i:i+step])}, "
                     f"{_blst(et[i:i+step])}, {_blst(ef[i:i+step])}, {_blst(ek[i:i+step])})")
    src = "def main() -> Bool:\n  " + " &&\n  ".join(calls) + "\n"
    ok, out = _bend_eval(src)
    print(f"{'PASS' if ok else 'FAIL'} replay_profile_exhaustive: "
          f"{len(xs)} cases — model tag == bind emulation on all; "
          f"prod agreement {cls['agree']}, declared divergence {cls['diverge']} "
          f"({out[:30]})")
    if not ok:
        fails.append(("replay_profile_exhaustive", "True{}", out[:120]))

# ---------------------------------------------------------------------------
# Transition protocol differentials (seam.bend).  Accounting rule (review
# BEND-ACCOUNT-01): every row of the declared population must be compared;
# any production exception outside the declared refusal class FAILS the
# check instead of being counted away.
# ---------------------------------------------------------------------------

def _bbool(b):
    return "True{}" if b else "False{}"

_REC_SRC = {"not_invoked": "seam.NotInvoked{}", "skipped": "seam.RSkipped{}",
            "rewritten": "seam.Rewritten{}"}
_DISP_CODE = {"applied": 0, "declared_noop": 1, "rejected": 2}   # 3 = refused
_SUB_CODE = {"landed": 0, "recovery_rewritten": 1, "declared_noop": 2, "skipped": 3,
             "failed_candidate_write": 4, "invariant_rejected": 5, "uncheckable": 6}
_REFUSED = "rejected requires a typed residual"

def _bend_conj(terms, chunk=24):
    """Bend source whose main is the conjunction of `terms`, chunked into
    helper defs so no single body nests too deep."""
    defs, names = [], []
    for i in range(0, len(terms), chunk):
        name = f"cj{i // chunk}"
        defs.append(f"def {name}() -> Bool:\n  " + " &&\n  ".join(terms[i:i + chunk]) + "\n")
        names.append(f"{name}()")
    return "\n".join(defs) + "\ndef main() -> Bool:\n  " + " && ".join(names or ["True{}"]) + "\n"

def _report(name, ok, detail, fails):
    print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")
    if not ok:
        fails.append((name, "see detail", detail[:120]))

def _seam_derive_check(fails):
    """Exhaustive same-input differential of production
    derive_operation_outcome against seam.derive_disp/derive_sub over its
    whole declared boolean/enum domain (lw,cw,mca,fcw x codes-nonempty x
    recovery x no-op declaration x identity-residuals = 384 rows; the two
    identity-residual ops are checked).  Production carrier refusal (rejected without a typed
    residual -> ValueError) is the model's Invalid disposition."""
    import hashlib
    import itertools
    from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, StructuralAction
    from lawvm.core.provenance import OperationSource, SourceAnchor
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.operation_calculus import (NoOpRecord, derive_operation_outcome,
                                               project_operation_identity)
    def mkop(source):
        return LegalOperation(op_id="seam-derive", sequence=1, action=StructuralAction.REPLACE,
                              target=LegalAddress(path=(("section", "1"),)),
                              payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="x"),
                              source=source)
    # idr=True: an op with no source carrier (production attaches identity
    # residuals).  idr=False: a synthetic artifact whose anchor hash is the
    # true sha256 of its declared bytes (no fabricated digest).
    clause = b"seam synthetic clause"
    sourced = OperationSource(statute_id="seam/synthetic", effective="2026-01-01",
                              source_anchor=SourceAnchor(
                                  source_artifact_id="seam-synthetic-artifact", byte_offset=0,
                                  byte_len=len(clause),
                                  quote_hash="sha256:" + hashlib.sha256(clause).hexdigest()))
    ops = {True: mkop(None), False: mkop(sourced)}
    idents = {idr: project_operation_identity(o) for idr, o in ops.items()}
    if not idents[True].residuals or idents[False].residuals:
        _report("seam_derive_exhaustive", False,
                f"identity residual premise broken: {idents[False].residuals}", fails)
        return
    st = IRNode(kind=IRNodeKind.BODY, label="0", children=())
    noop_rec = NoOpRecord(rule_id="seam.synthetic_noop", reason_code="idempotent")
    terms, rows, refused, unexpected = [], 0, 0, []
    domain = list(itertools.product((False, True), (False, True), (False, True), (False, True),
                                    (False, True), ("not_invoked", "skipped", "rewritten"),
                                    (False, True), (False, True)))
    for lw, cw, mca, fcw, codes, rec, noop, idr in domain:
        op, ident = ops[idr], idents[idr]
        try:
            o = derive_operation_outcome(
                operation=op, identity=ident, before_state=st, after_state=st,
                candidate_write=cw, landed_write=lw, materializer_claimed_applied=mca,
                failed_candidate_write=fcw,
                invariant_rejection_codes=("synthetic_code",) if codes else (),
                recovery_disposition=rec, recovery_reason_code="",
                no_op=noop_rec if noop else None, receipt_present=False)
            d, sb = _DISP_CODE[o.disposition.value], _SUB_CODE[o.subtype.value]
        except ValueError as e:
            if _REFUSED not in str(e):
                unexpected.append((lw, cw, mca, fcw, codes, rec, noop, idr, repr(e)))
                continue
            d, sb, refused = 3, None, refused + 1
        except Exception as e:  # any other production failure disqualifies the row
            unexpected.append((lw, cw, mca, fcw, codes, rec, noop, idr, repr(e)))
            continue
        rows += 1
        a7 = (f"{_bbool(lw)}, {_bbool(cw)}, {_bbool(mca)}, {_bbool(fcw)}, {_bbool(codes)}, "
              f"{_REC_SRC[rec]}, {_bbool(noop)}")
        terms.append(f"Nat.is_eq(seam.disp_code(seam.derive_disp({a7}, {_bbool(idr)})), {d}n)")
        if sb is not None:
            terms.append(f"Nat.is_eq(seam.sub_code(seam.derive_sub({a7})), {sb}n)")
    ok, out = _bend_eval(_bend_conj(terms))
    complete = rows == len(domain) == 384 and not unexpected
    _report("seam_derive_exhaustive", ok and complete,
            f"{rows}/{len(domain)} rows compared ({refused} production refusals == model Invalid), "
            f"{len(terms)} model terms, unexpected={unexpected[:2]} ({out[:30] if ok else out})", fails)
    # negative control: one deliberately wrong expectation must be refuted.
    bad = terms[0].rsplit(",", 1)[0] + ", 9n)"
    nok, nout = _bend_eval(_bend_conj([bad]))
    _report("seam_derive_adversarial", (not nok) and "False{}" in nout,
            f"wrong disposition code refuted ({nout[:30]})", fails)

def _seam_apply_check(IRNode, IRNodeKind, fails):
    """Real core apply_seam.apply_op vs seam.seam on identical encoded
    inputs: boundary_mode x candidate (in-region / out-of-region stale-like
    / unchanged) x materializer claim x failure(recover=skip) x no-op
    declaration = 72 attempts.  Compared: adopted state (complete tree),
    landed flag, outcome disposition.  Independently, each production
    attempt is checked against the protocol: landed <=> APPLIED, unlanded
    keeps the exact prestate, a failed candidate never becomes current."""
    import itertools
    from lawvm.core.apply_seam import ApplyFailure, ApplyProfile, MaterializeResult, apply_op
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource, StructuralAction
    from lawvm.core.mutation_boundary import operation_storage_boundary_prefixes
    from lawvm.core.operation_calculus import NoOpRecord

    def sec(label, text):
        return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)

    def body(*kids):
        return IRNode(kind=IRNodeKind.BODY, label="0", children=tuple(kids))

    base = body(sec("1", "old one"), sec("2", "old two"))
    op = LegalOperation(op_id="seam-apply", sequence=1, action=StructuralAction.REPLACE,
                        target=LegalAddress(path=(("section", "1"),)),
                        payload=sec("1", "new one"), source=OperationSource(statute_id="seam/test"))
    cands = {"in_region": body(sec("1", "new one"), sec("2", "old two")),
             "out_of_region": body(sec("1", "old one"), sec("2", "stale two")),
             "unchanged": base}
    allowed = operation_storage_boundary_prefixes(op)
    al_src = " <> ".join(f"({_bpath(p)})" for p in allowed) + " <> Nil{}" if allowed else "Nil{}"
    noop_rec = NoOpRecord(rule_id="seam.synthetic_noop", reason_code="idempotent")
    mode_src = {"off": "seam.MOff{}", "observe": "seam.MObserve{}", "block": "seam.MBlock{}"}
    terms, rows, unexpected, protocol_bad = [], 0, [], []
    classes = {}
    population = list(itertools.product(("off", "observe", "block"), cands,
                                        (False, True), (False, True), (False, True)))
    for mode, ck, mca, failed, noop in population:
        cand = cands[ck]

        def mat(before, typed_op, cand=cand, mca=mca, failed=failed, noop=noop):
            if before is not base:
                raise AssertionError("materializer not bound to the immediate prestate")
            failure = (ApplyFailure(op=typed_op, reason_code="seam_synthetic_failure",
                                    message="synthetic failure", state=before)
                       if failed else None)
            return MaterializeResult(new_state=cand, applied=mca, failure=failure,
                                     no_op=noop_rec if noop else None)

        profile = ApplyProfile(jurisdiction="syn", materializer=mat, boundary_mode=mode,
                               emit_receipts=True)
        try:
            ap = apply_op(base, op, provenance=None, profile=profile, source_statute="seam/test")
        except Exception as e:  # disqualifies the row; never counted as agreement
            unexpected.append((mode, ck, mca, failed, noop, repr(e)[:120]))
            continue
        rows += 1
        landed, st, disp = ap.applied, ap.new_state, ap.outcome.disposition.value
        if not ((landed == (disp == "applied")) and (landed or st is base)
                and (not landed or st == cand) and (not failed or st is base)):
            protocol_bad.append((mode, ck, mca, failed, noop, landed, disp))
        key = f"{disp}/{ap.outcome.subtype.value}"
        classes[key] = classes.get(key, 0) + 1
        x = (f"seam.seam({mode_src[mode]}, {_btree(base)}, {al_src}, {_btree(cand)}, "
             f"{_bbool(mca)}, {_bbool(failed)}, {_bbool(noop)})")
        terms.append(f"beq(seam.sout.landed({x}), {_bbool(landed)})")
        terms.append(f"Nat.is_eq(seam.disp_code(seam.sout.disp({x})), {_DISP_CODE[disp]}n)")
        terms.append(f"Nat.is_eq(kernel.paths_length(kernel.diff_positional(seam.sout.state({x}), {_btree(st)}, Nil{{}})), 0n)")
    ok, out = _bend_eval(_bend_conj(terms))
    complete = rows == len(population) == 72 and not unexpected
    _report("seam_apply_op_differential", ok and complete and not protocol_bad,
            f"{rows}/{len(population)} real apply_op attempts compared (state, landed, "
            f"disposition); protocol violations={protocol_bad[:2]}; unexpected={unexpected[:1]}; "
            f"classes={dict(sorted(classes.items()))} ({out[:30] if ok else out})", fails)

def _seam_stale_check(IRNode, IRNodeKind, fails):
    """seam_stale_not_adopted is MODEL-ONLY: production apply_op binds the
    prestate by construction (the materializer is handed `before`) and does
    not check that a returned candidate derives from it.  This differential
    feeds apply_op a contract-violating materializer that computes the
    candidate from the state BEFORE a prior op (a lost-update candidate) and
    measures, per boundary mode, whether production adopts it.  Production
    must equal seam.seam (the unbound model) on every row; rows where it
    lands a stale candidate are where seam_bound's protocol property is
    enforced only by the materializer contract, not by the seam."""
    from lawvm.core.apply_seam import ApplyProfile, MaterializeResult, apply_op
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource, StructuralAction
    from lawvm.core.mutation_boundary import operation_storage_boundary_prefixes

    def sec(label, text):
        return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)

    def body(*kids):
        return IRNode(kind=IRNodeKind.BODY, label="0", children=tuple(kids))

    p0 = body(sec("1", "old one"), sec("2", "old two"))
    priors = {"prior_outside_region": body(sec("1", "old one"), sec("2", "amended two")),
              "prior_inside_region": body(sec("1", "amended one"), sec("2", "old two"))}
    op = LegalOperation(op_id="seam-stale", sequence=2, action=StructuralAction.REPLACE,
                        target=LegalAddress(path=(("section", "1"),)),
                        payload=sec("1", "new one"), source=OperationSource(statute_id="seam/test"))
    stale_cand = body(sec("1", "new one"), sec("2", "old two"))   # computed from p0
    allowed = operation_storage_boundary_prefixes(op)
    al_src = " <> ".join(f"({_bpath(p)})" for p in allowed) + " <> Nil{}" if allowed else "Nil{}"
    mode_src = {"off": "seam.MOff{}", "observe": "seam.MObserve{}", "block": "seam.MBlock{}"}
    terms, rows, unexpected, adopted = [], 0, [], {}
    for prior, b1 in priors.items():
        for mode in mode_src:
            def mat(before, typed_op):          # violates the contract: ignores `before`
                return MaterializeResult(new_state=stale_cand, applied=True)
            profile = ApplyProfile(jurisdiction="syn", materializer=mat, boundary_mode=mode,
                                   emit_receipts=True)
            try:
                ap = apply_op(b1, op, provenance=None, profile=profile, source_statute="seam/test")
            except Exception as e:
                unexpected.append((prior, mode, repr(e)[:120]))
                continue
            rows += 1
            landed, st, disp = ap.applied, ap.new_state, ap.outcome.disposition.value
            lost = landed and prior == "prior_outside_region"
            adopted[f"{prior}/{mode}"] = ("LOST UPDATE" if lost else "landed") if landed else "rejected"
            x = (f"seam.seam({mode_src[mode]}, {_btree(b1)}, {al_src}, {_btree(stale_cand)}, "
                 f"True{{}}, False{{}}, False{{}})")
            xb = (f"seam.seam_bound({mode_src[mode]}, {_btree(b1)}, {al_src}, {_btree(p0)}, "
                  f"{_btree(stale_cand)}, True{{}}, False{{}}, False{{}})")
            terms.append(f"beq(seam.sout.landed({x}), {_bbool(landed)})")
            terms.append(f"Nat.is_eq(seam.disp_code(seam.sout.disp({x})), {_DISP_CODE[disp]}n)")
            terms.append(f"Nat.is_eq(kernel.paths_length(kernel.diff_positional(seam.sout.state({x}), {_btree(st)}, Nil{{}})), 0n)")
            terms.append(f"Bool.not(seam.sout.landed({xb}))")   # protocol: stale never lands
    ok, out = _bend_eval(_bend_conj(terms))
    _report("seam_stale_differential", ok and rows == 6 and not unexpected,
            f"{rows}/6 apply_op attempts with a stale (pre-prior-op) candidate: production == "
            f"seam.seam on all, seam_bound refuses all; production outcome per row: {adopted}; "
            f"unexpected={unexpected[:1]} ({out[:30] if ok else out})", fails)

def _bend_nat(body_src):
    """Run a generated file whose main returns a Nat; return int or None."""
    ok, out = _bend_eval(body_src)
    tail = out.strip().splitlines()[-1] if out.strip() else ""
    return int(tail[:-1]) if tail.endswith("n") and tail[:-1].isdigit() else None

def _nat_sum(indicators):
    """Bend Nat expression counting the True indicators (chunked)."""
    defs, names = [], []
    for i in range(0, len(indicators), 24):
        name = f"ns{i // 24}"
        body = "0n"
        for ind in reversed(indicators[i:i + 24]):
            body = f"Nat.add(b2n({ind}), {body})"
        defs.append(f"def {name}() -> Nat:\n  {body}\n")
        names.append(f"{name}()")
    total = "0n"
    for nm in reversed(names):
        total = f"Nat.add({nm}, {total})"
    return ("def b2n(b: Bool) -> Nat:\n  match b:\n    case True{}:\n      1n\n    case False{}:\n      0n\n"
            + "\n".join(defs) + f"\ndef main() -> Nat:\n  {total}\n")

def _boundary_check(IRNode, IRNodeKind, T, fails):
    """Mutation boundary (AGENTS §1.0) at the receipt.  Production side:
    tree_ops write (replace_at / remove_at / insert_after) and
    mutation_boundary.build_operation_mutation_boundary_report with the
    REAL LegalOperation-derived allowed prefixes.  Model side, same encoded
    inputs: (B) kernel diff+partition on the PRODUCTION before/after pair
    must agree on "unexplained is empty" for every applicable row,
    including deliberately misdeclared targets (adverse rows); (C)
    measured: rows where the boundary laws' premises hold and the model's
    own ws write equals the production write — on those rows the proved
    law's conclusion transfers to the production write."""
    from lawvm.core.ir import LegalAddress, LegalOperation, StructuralAction
    from lawvm.core import mutation_boundary as MB

    def sec(label, txt="", kids=()):
        return IRNode(kind=IRNodeKind.SECTION, label=label, text=txt, children=tuple(kids))

    def rt(kids):
        return IRNode(kind=IRNodeKind.PART, label="0", text="", children=tuple(kids))

    labels = ["1", "2", "3", "5", "23", "2."]
    trees = [(rt((sec(a), sec(b))), None) for a in labels for b in labels]
    trees += [(rt((sec("1", "", (sec(c), sec(d))), sec("4"))), ("section", "1"))
              for c in ["2", "3", "2."] for d in ["3", "5", "2"]]
    # two-host trees: the adverse rows write under host 1 but declare host 4
    twohost = [rt((sec("1", "", (sec(c),)), sec("4", "", (sec(c),)))) for c in labels]
    rows, na, terms, indicators_c, indicators_p, adverse_unexpl = 0, 0, [], [], [], 0
    gap_ind, gap_rows, unexpected, pref_terms = [], [], [], []

    def record(t, after, op, kind, spine, model_e, path, kprem=None):
        nonlocal rows, adverse_unexpl
        report = MB.build_operation_mutation_boundary_report(t, after, op)
        rows += 1
        prod_empty = not report.unexplained_changed_paths
        if kind == "replace_misdeclared" and not prod_empty:
            adverse_unexpl += 1
        al = report.allowed_prefixes
        al_src = " <> ".join(f"({_bpath(p)})" for p in al) + " <> Nil{}" if al else "Nil{}"
        t0, a0, s0 = _btree(t), _btree(after), _bpath(spine)
        terms.append(f"beq(kernel.paths_empty(kernel.ppart.un(kernel.partition(kernel.diff({t0}, {a0}), {al_src}))), {_bbool(prod_empty)})")
        if model_e is not None:
            prem = f"(kernel.wf({t0}) && (kernel.unique_walk({t0}, {s0}) && kernel.nodup_spine({t0}, {s0})))"
            if kprem is not None:   # same-key / key-changing replace premise, checked, not assumed
                prem = f"({prem} && {kprem})"
            same = f"Nat.is_eq(kernel.paths_length(kernel.diff_positional(kernel.ws({t0}, {s0}, {model_e}), {a0}, Nil{{}})), 0n)"
            indicators_p.append(prem)
            indicators_c.append(f"({prem} && {same})")
            # the model's allowed_prefixes must BE production's
            # operation_storage_boundary_prefixes for this op (not by construction)
            pref_terms.append(f"query.plist_eq(kernel.allowed_prefixes({model_e}, {s0}), {al_src})")
            gap_ind.append(f"({prem} && Bool.not({same}))")
            gap_rows.append((kind, tuple(c.label for c in t.children), path))

    for t, host in trees:
        top = [(("section", l),) for l in labels]
        nested = [(host, ("section", l)) for l in labels] if host else []
        for path in top + nested:
            for kind in ("replace_same", "replace_rekey", "repeal", "insert"):
                try:
                    if T.resolve(t, path) is None:
                        na += 1
                        continue
                    leaf = path[-1][1]
                    if kind == "insert":
                        container = path[:-1]
                        payload = sec("8", "ins")
                        after = T.insert_after(t, container, leaf, payload)
                        op = LegalOperation(op_id="mb", sequence=1, action=StructuralAction.INSERT,
                                            target=LegalAddress(path=(*container, ("section", "8"))),
                                            payload=payload)
                        model_e = f"kernel.InsertAfter{{{_lcode(leaf)}n, {_btree(payload)}}}"
                        spine = container
                    elif kind == "repeal":
                        after = T.remove_at(t, path)
                        op = LegalOperation(op_id="mb", sequence=1, action=StructuralAction.REPEAL,
                                            target=LegalAddress(path=path))
                        model_e, spine = "kernel.Remove{}", path
                    else:
                        payload = sec(leaf if kind == "replace_same" else "7", "new")
                        after = T.replace_at(t, path, payload)
                        op = LegalOperation(op_id="mb", sequence=1, action=StructuralAction.REPLACE,
                                            target=LegalAddress(path=path), payload=payload)
                        model_e, spine = f"kernel.Replace{{{_btree(payload)}}}", path
                    kp = None
                    if kind.startswith("replace"):
                        rsk = f"kernel.repl_same_key({_btree(payload)}, {_bpath(path)})"
                        kp = rsk if kind == "replace_same" else f"Bool.not({rsk})"
                    record(t, after, op, kind, spine, model_e, path, kp)
                except ValueError:
                    na += 1          # production refuses (ambiguous anchor): declared n/a
                except Exception as e:  # disqualifies; never silently counted
                    unexpected.append((kind, path, repr(e)[:100]))
    for t in twohost:
        c = t.children[0].children[0].label
        path, declared = (("section", "1"), ("section", c)), (("section", "4"), ("section", c))
        try:
            payload = sec(c, "new")
            after = T.replace_at(t, path, payload)
            op = LegalOperation(op_id="mb", sequence=1, action=StructuralAction.REPLACE,
                                target=LegalAddress(path=declared), payload=payload)
            record(t, after, op, "replace_misdeclared", path, None, path)
        except Exception as e:
            unexpected.append(("replace_misdeclared", path, repr(e)[:100]))
    ok, out = _bend_eval(_bend_conj(terms))
    n_prem = _bend_nat(_nat_sum(indicators_p))
    n_same = _bend_nat(_nat_sum(indicators_c))
    pok, pout = _bend_eval(_bend_conj(pref_terms))
    sok, sout = _bend_eval("def main() -> +List<Bool>:\n  " + " <> ".join(indicators_c) + " <> Nil{}\n")
    sflags = [tok == "True{}" for tok in sout.strip().strip("[]").split(", ")] if sout.startswith("[") else []
    same_by_kind = {}
    for f, (kind, _sibs, _path) in zip(sflags, gap_rows):
        if f:
            same_by_kind[kind] = same_by_kind.get(kind, 0) + 1
    gok, gout = _bend_eval("def main() -> +List<Bool>:\n  " + " <> ".join(gap_ind) + " <> Nil{}\n")
    flags = [tok == "True{}" for tok in gout.strip().strip("[]").split(", ")] if gout.startswith("[") else []
    gaps = {}
    if len(flags) == len(gap_rows):
        for f, (kind, sibs, path) in zip(flags, gap_rows):
            if f:
                key = f"{kind}:{'/'.join(s or '' for s in sibs)}@{path[-1][1]}"
                gaps[key] = gaps.get(key, 0) + 1
    complete = (not unexpected and rows == len(terms) and rows > 0
                and adverse_unexpl == len(twohost) and len(flags) == len(gap_rows)
                and pok and len(pref_terms) == len(gap_rows) and len(sflags) == len(gap_rows))
    _report("boundary_receipt_differential", ok and complete and n_prem is not None and n_same is not None,
            f"{rows} applicable rows compared ({na} declared n/a: unresolved/refused), model "
            f"accounting == production report on all; adverse misdeclared rows flagged "
            f"{adverse_unexpl}/{len(twohost)}; law premises hold on {n_prem}/{len(indicators_p)} write "
            f"rows, model write == production write on {n_same} of those {same_by_kind} (each such "
            f"row is covered by the proved boundary law for its kind); model allowed_prefixes == "
            f"production operation_storage_boundary_prefixes on {len(pref_terms) if pok else 'NOT all'}/"
            f"{len(pref_terms)} write rows; premise-holding rows "
            f"where the writes differ: {gaps}; unexpected={unexpected[:1]} "
            f"({out[:30] if ok else out})", fails)


def _move_check(IRNode, IRNodeKind, T, fails):
    """MOVE / RENUMBER (AGENTS §1.6), model-accounting differential — NO law.
    Same-container relabels are declared RENUMBER, cross-container MOVE.  Production
    tree_ops.move_at_witnessed moves one section between chapters (with and
    without relabel); the real MOVE LegalOperation's
    operation_storage_boundary_prefixes are [source parent, destination
    parent].  Model side on the PRODUCTION before/after pair: kernel diff +
    partition agrees with the production report on "unexplained is empty";
    the landed node is the source node relabelled (content conserved, raw
    lookup); the source is vacated.  Adverse rows declare the wrong
    destination container and must be flagged by both."""
    from lawvm.core.ir import LegalAddress, LegalOperation, StructuralAction
    from lawvm.core import mutation_boundary as MB

    def sec(label, txt="", kids=()):
        return IRNode(kind=IRNodeKind.SECTION, label=label, text=txt, children=tuple(kids))

    def ch(label, kids):
        return IRNode(kind=IRNodeKind.CHAPTER, label=label, text="", children=tuple(kids))

    def rt(kids):
        return IRNode(kind=IRNodeKind.PART, label="0", text="", children=tuple(kids))

    terms, rows, refused, unexpected, adverse_flagged, adverse = [], 0, 0, [], 0, 0
    for a in ("1", "2", "3"):
        for b in ("1", "5"):
            t = rt([ch("1", (sec(a, "moving", (sec("9", "inner"),)), sec("4", "stay"))),
                    ch("2", (sec(b, "there"),)), ch("3", ())])
            src = (("chapter", "1"), ("section", a))
            for dest_ch in ("1", "2", "3"):
                for lbl in (None, "7", "5"):
                    if dest_ch == "1" and lbl is None:
                        continue          # same container, same label: not a migration
                    dparent = (("chapter", dest_ch),)
                    action = StructuralAction.RENUMBER if dest_ch == "1" else StructuralAction.MOVE
                    landed = lbl if lbl is not None else a
                    try:
                        out = T.move_at_witnessed(t, src, dparent, destination_label=lbl)
                    except ValueError:
                        refused += 1          # occupied destination / guard: declared n/a
                        continue
                    except Exception as e:
                        unexpected.append((a, b, dest_ch, lbl, repr(e)[:100]))
                        continue
                    # adverse (MOVE only): declare the OTHER destination chapter.  A
                    # RENUMBER's changes stay under the source parent, which every
                    # declaration covers, so a wrong destination is not adverse there.
                    decls = [(dest_ch, False)]
                    if dest_ch != "1":
                        decls.append(("3" if dest_ch == "2" else "2", True))
                    for declared_ch, is_adverse in decls:
                        op = LegalOperation(op_id="mv", sequence=1, action=action,
                                            target=LegalAddress(path=src),
                                            destination=LegalAddress(path=(("chapter", declared_ch), ("section", landed))))
                        rep = MB.build_operation_mutation_boundary_report(t, out.tree, op)
                        prod_empty = not rep.unexplained_changed_paths
                        rows += 1
                        if is_adverse:
                            adverse += 1
                            adverse_flagged += not prod_empty
                        al = rep.allowed_prefixes
                        al_src = " <> ".join(f"({_bpath(p)})" for p in al) + " <> Nil{}" if al else "Nil{}"
                        t0, a0 = _btree(t), _btree(out.tree)
                        terms.append(f"beq(kernel.paths_empty(kernel.ppart.un(kernel.partition(kernel.diff({t0}, {a0}), {al_src}))), {_bbool(prod_empty)})")
                    moved = T.resolve(t, src)
                    relab = IRNode(kind=moved.kind, label=landed, text=moved.text, attrs=moved.attrs, children=moved.children)
                    dpath = dparent + (("section", landed),)
                    terms.append(f"query.at_is(kernel.node_at({_btree(out.tree)}, {_bpath(dpath)}), {_btree(relab)})")
                    terms.append(f"query.at_none(kernel.node_at({_btree(out.tree)}, {_bpath(src)}))")
                    terms.append(f"query.at_is(kernel.node_at({_btree(t)}, {_bpath(src)}), {_btree(moved)})")
                    if out.audit.audit_status == "violation":
                        unexpected.append((a, b, dest_ch, lbl, "witnessed receipt audit violation"))
    ok, out_s = _bend_eval(_bend_conj(terms))
    _report("move_accounting_differential",
            ok and rows > 0 and not unexpected and adverse > 0 and adverse_flagged == adverse,
            f"{rows} move receipts compared ({refused} production refusals n/a): model diff+partition "
            f"== production report on all; landed node == relabelled source and source vacated "
            f"(raw lookup) on every move; adverse wrong-destination rows flagged {adverse_flagged}/{adverse}; "
            f"unexpected={unexpected[:1]} ({out_s[:30] if ok else out_s})", fails)

def _same_moment_check(IRNode, IRNodeKind, fails):
    """Same-moment planning (temporal.bend) vs production, exhaustive over a
    bounded op domain: effective date {"", d1, d2} x target {(), s1, s2} x
    affecting act {"", A, B} x action {REPEAL, REPLACE, INSERT} = 81 ops, all
    81 x 81 ordered pairs.  Production: detected_same_moment_conflicts_from_ops
    (conflict detected?) and order_ops with no precedence claims (both
    withheld / both accepted).  Model: tm.conflict and tm.plan2(.., 0n)."""
    import itertools
    from lawvm.core.cross_act_same_moment import detected_same_moment_conflicts_from_ops
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource, StructuralAction
    from lawvm.core.op_ordering import OrderingProfile, order_ops

    dates = {"": 0, "2020-01-01": 1, "2021-01-01": 2}
    targets = {(): 0, (("section", "1"),): 1, (("section", "2"),): 2}
    acts = {"": 0, "act/A": 1, "act/B": 2}
    kinds = {StructuralAction.REPEAL: "tm.Repeal{}", StructuralAction.REPLACE: "tm.Replace{}",
             StructuralAction.INSERT: "tm.Other{}"}
    dom = list(itertools.product(dates, targets, acts, kinds))
    defs = []
    for i, (d, t, a, k) in enumerate(dom):
        defs.append(f"def so{i}() -> tm.Op:\n  tm.Op{{{i}n, {dates[d]}n, {targets[t]}n, {acts[a]}n, {kinds[k]}}}\n")

    def mk(i, seq):
        d, t, a, k = dom[i]
        payload = IRNode(kind=IRNodeKind.SECTION, label="9", text="p") if k is not StructuralAction.REPEAL else None
        return LegalOperation(op_id=f"o{i}-{seq}", sequence=seq, action=k, target=LegalAddress(path=t),
                              payload=payload, source=OperationSource(statute_id=a, effective=d))

    terms, unexpected, classes = [], [], {}
    for i in range(len(dom)):
        for j in range(len(dom)):
            try:
                l, r = mk(i, 1), mk(j, 2)
                det = bool(detected_same_moment_conflicts_from_ops([l, r]))
                res = order_ops([l, r], OrderingProfile(finder_kind_prefix="bend"))
                acc = {op.op_id for op in res.ops}
                code = 2 if acc == {l.op_id, r.op_id} else 0 if not acc else None
                if code is None:
                    unexpected.append((i, j, "one participant withheld"))
                    continue
            except Exception as e:
                unexpected.append((i, j, repr(e)[:100]))
                continue
            key = ("conflict" if det else "no_conflict") + ("/withheld" if code == 0 else "/independent")
            classes[key] = classes.get(key, 0) + 1
            terms.append(f"(beq(tm.conflict(so{i}(), so{j}()), {_bbool(det)}) && "
                         f"Nat.is_eq(tm.plan_code(tm.plan2(so{i}(), so{j}(), 0n)), {code}n))")
    src = "\n".join(defs) + "\n" + _bend_conj(terms, chunk=64)
    ok, out = _bend_eval(src)
    _report("same_moment_differential", ok and not unexpected and len(terms) == len(dom) ** 2,
            f"{len(terms)}/{len(dom) ** 2} ordered op pairs: model conflict == production "
            f"detected_same_moment_conflicts_from_ops and model plan == production order_ops "
            f"(no precedence claims) on all; classes={classes}; unexpected={unexpected[:1]} "
            f"({out[:30] if ok else out[:300]})", fails)

_PREC_DEFS = """def pwin(p: tm.Plan) -> Nat:
  match p:
    case tm.Withheld{}:
      0n
    case tm.Last{i}:
      (2n + i : Nat)
    case tm.Independent{}:
      1n
"""

def _precedence_check(IRNode, IRNodeKind, fails):
    """The precedence-winner branch of tm.plan2 vs production order_ops with
    one SameMomentPrecedenceClaim, over the same 81-op domain as
    same_moment_differential: all 6561 ordered pairs x claimed winner act
    {A, B, C} (C is never a participant).  The claim names the pair's two
    affecting acts, the pair's date and target, and a recognized basis;
    production validation decides whether it binds.  Observed: both withheld
    (0), both accepted in temporal order (Independent, 1), or both accepted
    under validated_same_moment_precedence with the winner last (Last{id},
    2+id).  Extra rows: two validated claims naming different winners for one
    conflict; production must withhold, which the model states as w = 0n (no
    validated winner).  A winner_op_id is not modeled."""
    import itertools
    from lawvm.core import cross_act_same_moment as X
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource, StructuralAction
    from lawvm.core.op_ordering import OrderingProfile, order_ops

    dates = {"": 0, "2020-01-01": 1, "2021-01-01": 2}
    targets = {(): 0, (("section", "1"),): 1, (("section", "2"),): 2}
    acts = {"": 0, "act/A": 1, "act/B": 2}
    winners = {"act/A": 1, "act/B": 2, "act/C": 3}
    kinds = {StructuralAction.REPEAL: "tm.Repeal{}", StructuralAction.REPLACE: "tm.Replace{}",
             StructuralAction.INSERT: "tm.Other{}"}
    dom = list(itertools.product(dates, targets, acts, kinds))
    defs = [f"def so{i}() -> tm.Op:\n  tm.Op{{{i}n, {dates[d]}n, {targets[t]}n, {acts[a]}n, {kinds[k]}}}\n"
            for i, (d, t, a, k) in enumerate(dom)]

    def mk(i, seq):
        d, t, a, k = dom[i]
        payload = IRNode(kind=IRNodeKind.SECTION, label="9", text="p") if k is not StructuralAction.REPEAL else None
        return LegalOperation(op_id=f"o{i}-{seq}", sequence=seq, action=k, target=LegalAddress(path=t),
                              payload=payload, source=OperationSource(statute_id=a, effective=d))

    def claim(cid, l, r, w):
        det = X.detected_same_moment_conflicts_from_ops([l, r])
        target = det[0].affected_target if det else str(l.target)
        return X.SameMomentPrecedenceClaim(
            claim_id=cid, claim_kind=X.SAME_MOMENT_PRECEDENCE_CLAIM_KIND,
            effective_date=l.source.effective, affected_target=target,
            conflicting_affecting_acts=(l.source.statute_id, r.source.statute_id),
            winner_affecting_act_id=w, basis=X.BASIS_LATER_ENACTMENT)

    def observe(l, r, claims, i, j):
        res = order_ops([l, r], OrderingProfile(finder_kind_prefix="bend", precedence_claims=tuple(claims)))
        acc = [op.op_id for op in res.ops]
        stages = {d.stage for d in res.justification}
        if not acc:
            return 0
        if sorted(acc) != sorted([l.op_id, r.op_id]):
            return None
        if stages == {"validated_same_moment_precedence"}:
            return 2 + (i if acc[-1] == l.op_id else j)
        if stages == {"temporal_sequence_stable"}:
            return 1
        return None

    terms, unexpected, classes = [], [], {}
    for i in range(len(dom)):
        for j in range(len(dom)):
            l, r = mk(i, 1), mk(j, 2)
            for wn, wc in winners.items():
                try:
                    code = observe(l, r, [claim("c1", l, r, wn)], i, j)
                except Exception as e:
                    unexpected.append((i, j, wn, repr(e)[:100]))
                    continue
                if code is None:
                    unexpected.append((i, j, wn, "unclassified production outcome"))
                    continue
                key = "withheld" if code == 0 else "independent" if code == 1 else "winner_last"
                classes[key] = classes.get(key, 0) + 1
                terms.append(f"Nat.is_eq(pwin(tm.plan2(so{i}(), so{j}(), {wc}n)), {code}n)")
    disagree = 0
    for i in range(len(dom)):
        for j in range(len(dom)):
            l, r = mk(i, 1), mk(j, 2)
            if not X.detected_same_moment_conflicts_from_ops([l, r]):
                continue
            try:
                code = observe(l, r, [claim("c1", l, r, l.source.statute_id),
                                      claim("c2", l, r, r.source.statute_id)], i, j)
            except Exception as e:
                unexpected.append((i, j, "disagree", repr(e)[:100]))
                continue
            if code is None:
                unexpected.append((i, j, "disagree", "unclassified production outcome"))
                continue
            disagree += 1
            classes["disagree_withheld" if code == 0 else "disagree_other"] = classes.get(
                "disagree_withheld" if code == 0 else "disagree_other", 0) + 1
            terms.append(f"Nat.is_eq(pwin(tm.plan2(so{i}(), so{j}(), 0n)), {code}n)")
    src = _PREC_DEFS + "\n".join(defs) + "\n" + _bend_conj(terms, chunk=64)
    ok, out = _bend_eval(src)
    want = 3 * len(dom) ** 2 + disagree
    _report("precedence_winner_differential", ok and not unexpected and len(terms) == want and disagree > 0,
            f"{len(terms)}/{want} rows (6561 pairs x winner {{A, B, C}} + {disagree} disagreeing-claim "
            f"conflicts): model tm.plan2 == production order_ops with the claim(s) (withheld / "
            f"independent / validated winner last) on all; classes={classes}; "
            f"unexpected={unexpected[:1]} ({out[:30] if ok else out[:300]})", fails)

def _bplist(paths):
    return " <> ".join(f"({_bpath(p)})" for p in paths) + " <> Nil{}" if paths else "Nil{}"

def _bkey(kind, label):
    return f"kernel.Step{{{_bnat(_kcode(kind))}, kernel.norm({_bnat(_lcode(label))})}}"

def _model_norm(code):
    return code - 9 * (code // 10)

def _query_check(IRNode, IRNodeKind, T, fails):
    """Derived label index vs traversal (query.bend).  Production side:
    tree_ops.find_all with and without build_label_index, unscoped and
    scoped.  Model side, same encoded trees: look(idx) and trav (equal by
    LAWS.index_lookup_agrees) against BOTH production unscoped answers, and
    look_scoped against the production index-scoped answer.  The production
    scoped traversal is compared too and its disagreements with the index are
    counted by class — those are the reported counterexample (see
    query_index_traversal_divergence)."""
    def sec(label, kids=()):
        return IRNode(kind=IRNodeKind.SECTION, label=label, text="", children=tuple(kids))

    def ch(label, kids):
        return IRNode(kind=IRNodeKind.CHAPTER, label=label, text="", children=tuple(kids))

    def rt(kids):
        return IRNode(kind=IRNodeKind.PART, label="0", text="", children=tuple(kids))

    labels = ["1", "2", "2.", "3"]
    # profile premise: model norm-equality == production _norm equality on the
    # label set (excludes the 2-digit digit-sum coarseness).
    prem = all((_model_norm(_lcode(a)) == _model_norm(_lcode(b))) == (T._norm(a) == T._norm(b))
               for a in labels for b in labels)
    trees = []
    for a in labels:
        for b in labels:
            for x in ("2", "2."):
                for y in ("1", "2"):
                    chs = [ch(a, (sec("1"), sec(x))), ch(b, (sec(y),))]
                    trees.append(rt(chs))
                    trees.append(rt([sec("1")] + chs))
    unscoped_q = [("section", "1"), ("section", "2"), ("section", "2."), ("chapter", "2")]
    scoped_q = [(("section", l), ("chapter", c)) for l in ("1", "2") for c in ("1", "2", "3")]
    defs, terms, unexpected, s0_ind = [], [], [], []
    rows_u = rows_s = prod_u_disagree = find_disagree = 0
    s_div = {}
    neg_term = None
    for i, t in enumerate(trees):
        defs.append(f"def qt{i}() -> kernel.Tree:\n  {_btree(t)}\n")
        try:
            idx = T.build_label_index(t)
            for kind, lab in unscoped_q:
                u0 = T.find_all(t, kind, lab)
                u1 = T.find_all(t, kind, lab, label_index=idx)
                rows_u += 1
                prod_u_disagree += u0 != u1
                find_disagree += T.find(t, kind, lab) != T.find(t, kind, lab, label_index=idx)
                k = _bkey(kind, lab)
                terms.append(f"(query.plist_eq(query.look(query.idx(qt{i}(), Nil{{}}), {k}), {_bplist(u1)}) && "
                             f"query.plist_eq(query.trav(qt{i}(), Nil{{}}, {k}), {_bplist(u0)}))")
                if neg_term is None and u1:
                    neg_term = (f"query.plist_eq(query.look(query.idx(qt{i}(), Nil{{}}), {k}), "
                                f"{_bplist(u1[:-1])})")
            for (kind, lab), (sk, sl) in scoped_q:
                s0 = T.find_all(t, kind, lab, sk, sl)
                s1 = T.find_all(t, kind, lab, sk, sl, label_index=idx)
                rows_s += 1
                if s0 != s1:
                    sp = T.find_all(t, sk, sl, label_index=idx)
                    cls = ("duplicate_raw_scope" if len(set(sp)) < len(sp)
                           else "normalized_scope_collision" if len({p[-1][1] for p in sp}) > 1
                           else "other")
                    s_div[cls] = s_div.get(cls, 0) + 1
                ks_, kt_ = _bkey(sk, sl), _bkey(kind, lab)
                terms.append(f"(query.plist_eq(query.look_scoped(query.idx(qt{i}(), Nil{{}}), {ks_}, {kt_}), {_bplist(s1)}) && "
                             f"query.plist_eq(query.trav_sc(qt{i}(), Nil{{}}, {ks_}, {kt_}), {_bplist(s1)}))")
                s0_ind.append(f"query.plist_eq(query.trav_sc(qt{i}(), Nil{{}}, {ks_}, {kt_}), {_bplist(s0)})")
        except Exception as e:  # disqualifies; never silently counted
            unexpected.append((i, repr(e)[:100]))
    tree_src = "\n".join(defs) + "\n"
    ok, out = _bend_eval(tree_src + _bend_conj(terms))
    n_s0 = _bend_nat(tree_src + _nat_sum(s0_ind))
    complete = (prem and not unexpected and rows_u + rows_s == len(terms) and rows_u > 0
                and prod_u_disagree == 0 and find_disagree == 0 and "other" not in s_div
                and n_s0 is not None and n_s0 == rows_s - sum(s_div.values()))
    _report("query_index_differential", ok and complete,
            f"{rows_u} unscoped rows: model look(idx) == production indexed find_all and model "
            f"trav == production traversal find_all on all (production self-disagreements "
            f"{prod_u_disagree}, find first-match disagreements {find_disagree}); {rows_s} scoped rows: "
            f"model look_scoped == semantic trav_sc (LAWS.scoped_index_agrees) == production indexed "
            f"scoped find_all on all; production no-index scoped find_all == trav_sc on {n_s0}/{rows_s} "
            f"(disagreeing rows by class {s_div}); label premise={prem}; "
            f"unexpected={unexpected[:1]} ({out[:30] if ok else out})", fails)
    # negative control: a dropped path must be detected (False{}).
    nok, nout = _bend_eval(tree_src + f"def main() -> Bool:\n  {neg_term or 'True{}'}\n")
    _report("query_index_adversarial", neg_term is not None and not nok and "False{}" in nout,
            f"dropped-path answer detected={not nok} ({nout[:40]})", fails)

def _div_state(bug, fixed):
    return "diverges" if bug else "fixed" if fixed else "unexpected"

def _query_divergence_check(IRNode, IRNodeKind, T, fails):
    """DISCLOSED production divergence (reported, not fixed): tree_ops.find /
    find_all answer differently with and without a label index.  The model's
    index semantics agrees with the production index side on the encodable
    classes; the traversal side re-resolves scope paths with normalized
    first-match resolve, and indexes no unlabeled nodes."""
    def n(k, label, kids=()):
        return IRNode(kind=IRNodeKind(k), label=label, text="", children=tuple(kids))
    seen, model_terms = [], []
    try:
        # (1) duplicate raw scope: section 2 lives only in the second chapter 3
        t1 = n("part", "0", [n("chapter", "3", [n("section", "1")]), n("chapter", "3", [n("section", "2")])])
        i1 = T.build_label_index(t1)
        a0, a1 = T.find_all(t1, "section", "2", "chapter", "3"), T.find_all(t1, "section", "2", "chapter", "3", label_index=i1)
        seen.append(("duplicate_raw_scope", _div_state(a0 == [] and a1 == [(("chapter", "3"), ("section", "2"))], a0 == a1)))
        model_terms.append(f"query.plist_eq(query.look_scoped(query.idx({_btree(t1)}, Nil{{}}), "
                           f"{_bkey('chapter', '3')}, {_bkey('section', '2')}), {_bplist(a1)})")
        # (2) normalized scope collision "2" / "2.": phantom path + missed match
        t2 = n("part", "0", [n("chapter", "2", [n("section", "1")]), n("chapter", "2.", [n("section", "5")])])
        i2 = T.build_label_index(t2)
        b0, b1 = T.find_all(t2, "section", "1", "chapter", "2"), T.find_all(t2, "section", "1", "chapter", "2", label_index=i2)
        phantom = (("chapter", "2."), ("section", "1"))
        seen.append(("normalized_scope_collision", _div_state(phantom in b0 and T.resolve(t2, phantom) is not None
                     and b1 == [(("chapter", "2"), ("section", "1"))], b0 == b1)))
        model_terms.append(f"query.plist_eq(query.look_scoped(query.idx({_btree(t2)}, Nil{{}}), "
                           f"{_bkey('chapter', '2')}, {_bkey('section', '1')}), {_bplist(b1)})")
        # (3) empty-normalized query "." vs an unlabeled node (outside the
        # model's label plane: production-only observation)
        t3 = n("part", "0", [n("section", None), n("section", ".")])
        i3 = T.build_label_index(t3)
        c0, c1 = T.find(t3, "section", "."), T.find(t3, "section", ".", label_index=i3)
        seen.append(("unlabeled_empty_norm", _div_state(c0 == (("section", ""),) and c1 == (("section", "."),), c0 == c1)))
    except Exception as e:
        seen.append(("unexpected", repr(e)[:100]))
    ok, out = _bend_eval("def main() -> Bool:\n  " + " && ".join(model_terms) + "\n")
    allseen = len(seen) == 3 and all(v in ("diverges", "fixed") for _, v in seen)
    _report("query_index_traversal_divergence", allseen and ok,
            f"production index/traversal divergence per class (diverges = reported bug still "
            f"present, fixed = no-index answer now equals the index answer): {seen}; model index semantics == "
            f"production index side on the encodable classes ({out[:30] if ok else out})", fails)

def _commitment_check(IRNode, IRNodeKind, fails):
    """V0 structural_subtree_hash (attrs-blind) vs canonical_state_head (full
    IR JSON) vs the model: erase-then-node_eq (V0) and node_eq (full)."""
    from lawvm.core.ir_helpers import structural_subtree_hash as H
    from lawvm.core.state_head import canonical_state_head as R

    def s(attrs, text="x"):
        return IRNode(kind=IRNodeKind.SECTION, label="1", text=text, children=(), attrs=attrs)
    pairs = [("restrict_start_date", s({"RestrictStartDate": "2020-01-01"}), s({"RestrictStartDate": "2021-06-01"})),
             ("attr_absent_vs_present", s({}), s({"RestrictStartDate": "2020-01-01"})),
             ("text_differs", s({}, "x"), s({}, "y")),
             ("identical", s({"RestrictStartDate": "2020-01-01"}), s({"RestrictStartDate": "2020-01-01"}))]
    terms, obs = [], []
    try:
        for name, a, b in pairs:
            v0_eq, root_eq = H(a) == H(b), R(a) == R(b)
            obs.append((name, v0_eq, root_eq))
            ea, eb = _btree(a), _btree(b)
            terms.append(f"beq(kernel.node_eq(query.erase({ea}), query.erase({eb})), {_bbool(v0_eq)}) && "
                         f"beq(kernel.node_eq({ea}, {eb}), {_bbool(root_eq)}) && "
                         f"beq(query.v0_conflates({ea}, {eb}), {_bbool(v0_eq and not root_eq)})")
    except Exception as e:
        obs.append(("unexpected", repr(e)[:100]))
    ok, out = _bend_eval(_bend_conj(terms))
    conflated = [n for n, v0, r in obs if v0 and not r]
    _report("commitment_strength_differential",
            ok and len(terms) == len(pairs) and conflated == ["restrict_start_date", "attr_absent_vs_present"],
            f"(name, V0-equal, root-equal)={obs}; model erase/node_eq agree on all; V0 conflates "
            f"{conflated} which the full root separates ({out[:30] if ok else out})", fails)


def _insert_sorted_check(IRNode, IRNodeKind, T, fails):
    """Sorted insertion (sorted_insert.bend) vs production tree_ops.insert_sorted
    with the default label sort key, exhaustive over sibling lists of length
    0..3 drawn from {section, chapter} x labels {"1", "2", "2a", "10"} (585
    lists) x every inserted (kind, label) of that domain = 4680 rows.  The
    model key is the rank of production default_label_sort_key over the label
    domain.  Compared: the identity order of the resulting children."""
    import itertools
    kinds = {"section": 0, "chapter": 1}
    labels = ["1", "2", "2a", "10"]
    keys = sorted({T.default_label_sort_key(lb) for lb in labels})
    rank = {lb: keys.index(T.default_label_sort_key(lb)) for lb in labels}
    dom = list(itertools.product(kinds, labels))

    def node(k, lb, i):
        return IRNode(kind=IRNodeKind(k), label=lb, text=f"n{i}")

    terms, unexpected = [], []
    for n in range(4):
        for seq in itertools.product(dom, repeat=n):
            kids = [node(k, lb, i) for i, (k, lb) in enumerate(seq)]
            parent = IRNode(kind=IRNodeKind.BODY, label="0", children=tuple(kids))
            cs = _blst([f"si.C{{{kinds[k]}n, {rank[lb]}n, {i}n}}" for i, (k, lb) in enumerate(seq)]) if seq else "Nil{}"
            for k, lb in dom:
                x = node(k, lb, 99)
                try:
                    out = T.insert_sorted(parent, (), x)
                except Exception as e:
                    unexpected.append((seq, k, lb, repr(e)[:80]))
                    continue
                ids = []
                for c in out.children:
                    hit = [i for i, kid in enumerate(kids) if kid is c]
                    ids.append(99 if c is x else hit[0] if hit else -1)
                if -1 in ids:
                    unexpected.append((seq, k, lb, "child not traceable"))
                    continue
                terms.append(f"nleq(si.ids(si.ins({cs}, si.C{{{kinds[k]}n, {rank[lb]}n, 99n}})), "
                             f"{_blst([f'{i}n' for i in ids])})")
    ok, out_s = _bend_eval(_CUT_DEFS + _bend_conj(terms, chunk=64))
    _report("insert_sorted_differential", ok and not unexpected and len(terms) == 4680,
            f"{len(terms)}/4680 (siblings, inserted child) rows: model si.ins child order == production "
            f"tree_ops.insert_sorted on all; unexpected={unexpected[:1]} ({out_s[:30] if ok else out_s[:300]})",
            fails)


_LIN_KIND = {"chapter": 10, "section": 20}


def _lin_codes(address):
    """Nat step codes of a production LegalAddress path (chapter c -> 10+c,
    section s -> 20+s); lin.pcode of the code list is c0 + 100*c1 + ..."""
    return [_LIN_KIND[k] + int(lb) for k, lb in address.path]


def _lin_path(address):
    return _blst([f"{c}n" for c in _lin_codes(address)])


def _lin_pcode(address):
    return sum(c * 100 ** i for i, c in enumerate(_lin_codes(address)))


def _lin_resolve(start, evs, as_of_date):
    """Production current_address_from_migration_events as the model code:
    0 = LineageBranchAmbiguityError, else 1 + pcode(address)."""
    from lawvm.core.timeline import current_address_from_migration_events
    from lawvm.core.timeline_lineage import LineageBranchAmbiguityError
    try:
        return 1 + _lin_pcode(current_address_from_migration_events(start, evs, as_of_date=as_of_date))
    except LineageBranchAmbiguityError:
        return 0


def _lin_events(seq, dates):
    from lawvm.core.provenance import MigrationEvent
    evs = tuple(MigrationEvent(event_id=f"e{i}", kind="renumber", from_address=a, to_address=b,
                               effective=dates[f]) for i, (f, a, b) in enumerate(seq))
    es = _blst([f"lin.Ev{{{f}n, {_lin_path(a)}, {_lin_path(b)}}}" for f, a, b in seq]) if seq else "Nil{}"
    return evs, es


def _lineage_check(fails):
    """Migration lineage waves (lineage.bend) vs production
    timeline.current_address_from_migration_events, exhaustive over event
    lists of length 0..3 drawn from effective {2001, 2002} x source x
    destination over the one-step addresses section 1/2/3 (18 events, 6175
    lists), from the occupant of section 1, at as_of none / 2001 / 2002
    (18525 rows).  Production LineageBranchAmbiguityError is the model's
    branch residual (code 0); otherwise the resolved address is compared.
    Starting at section 1 is without loss of generality: the addresses are
    interchangeable in both the model and production."""
    import itertools
    from lawvm.core.ir import LegalAddress
    addrs = [LegalAddress(path=(("section", lb),)) for lb in ("1", "2", "3")]
    dates = {1: "2001-01-01", 2: "2002-01-01"}
    dom = [(f, a, b) for f in dates for a in addrs for b in addrs]
    terms, unexpected, branches = [], [], 0
    for n in range(4):
        for seq in itertools.product(dom, repeat=n):
            evs, es = _lin_events(seq, dates)
            for as_of in (0, 1, 2):
                try:
                    want = _lin_resolve(addrs[0], evs, dates.get(as_of, ""))
                except Exception as e:
                    unexpected.append((seq, as_of, repr(e)[:80]))
                    continue
                branches += want == 0
                terms.append(f"Nat.is_eq(lin.lcode(lin.lineage({_lin_path(addrs[0])}, {es}, {as_of}n, 2n)), {want}n)")
    ok, out_s = _bend_eval(_bend_conj(terms, chunk=64))
    _report("lineage_wave_differential", ok and not unexpected and len(terms) == 18525,
            f"{len(terms)}/18525 (events, as_of) rows: model lin.lineage == production "
            f"current_address_from_migration_events on all ({branches} branch refusals); "
            f"unexpected={unexpected[:1]} ({out_s[:30] if ok else out_s[:300]})", fails)


def _lineage_prefix_check(fails):
    """Prefix rewriting (a chapter renumber carries its sections) vs
    production current_address_from_migration_events over two-level
    addresses chapter 1/2 and chapter c / section 1/2.  Events are same-level
    renumbers (chapter -> chapter, section -> section; 20 per date) at
    effective {2001, 2002}.  Rows: every list of length 0..2 (1641) from the
    occupant of chapter 1 / section 1 and of chapter 1, at as_of none and
    2001 (6564); plus every list of length 3 on 2001 from chapter 1 /
    section 1 (8000).  14564 rows."""
    import itertools
    from lawvm.core.ir import LegalAddress
    ch = [LegalAddress(path=(("chapter", str(c)),)) for c in (1, 2)]
    sec = [LegalAddress(path=(("chapter", str(c)), ("section", str(s)))) for c in (1, 2) for s in (1, 2)]
    dates = {1: "2001-01-01", 2: "2002-01-01"}

    def one(f):
        return [(f, a, b) for a in ch for b in ch] + [(f, a, b) for a in sec for b in sec]

    dom = one(1) + one(2)
    rows = [(seq, start, as_of) for n in range(3) for seq in itertools.product(dom, repeat=n)
            for start in (sec[0], ch[0]) for as_of in (0, 1)]
    rows += [(seq, sec[0], 0) for seq in itertools.product(one(1), repeat=3)]
    terms, unexpected, classes = [], [], {}
    for seq, start, as_of in rows:
        evs, es = _lin_events(seq, dates)
        try:
            want = _lin_resolve(start, evs, dates.get(as_of, ""))
        except Exception as e:
            unexpected.append((seq, as_of, repr(e)[:80]))
            continue
        key = "branch" if want == 0 else "moved" if want != 1 + _lin_pcode(start) else "stayed"
        classes[key] = classes.get(key, 0) + 1
        terms.append(f"Nat.is_eq(lin.lcode(lin.lineage({_lin_path(start)}, {es}, {as_of}n, 2n)), {want}n)")
    ok, out_s = _bend_eval(_bend_conj(terms, chunk=64))
    _report("lineage_prefix_differential", ok and not unexpected and len(terms) == 14564,
            f"{len(terms)}/14564 (start, events, as_of) rows over two-level addresses: model lin.lineage "
            f"== production current_address_from_migration_events on all; classes={classes}; "
            f"unexpected={unexpected[:1]} ({out_s[:30] if ok else out_s[:300]})", fails)


def _provision_lineage_check(IRNode, IRNodeKind, fails):
    """provision_lineage (lin.plin) vs production timeline.provision_lineage:
    the lineage's occupancy windows clip each address's versions.  Addresses
    section 1/2/3; event lists of length 0..2 over effective {2001, 2002} x
    source x destination (343 lists); 7 timeline assignments (the 6
    permutations of three version histories over 2000..2003, with content
    and repeal versions on the move dates, plus one with section 3 absent);
    start section 1/2/3; as_of none / 2000 / 2001 / 2002 / 2003.  36015
    rows.  Compared: the returned version ids in order, or the branch
    refusal (LineageBranchAmbiguityError)."""
    import itertools
    from lawvm.core.ir import LegalAddress, ProvisionTimeline, ProvisionVersion
    from lawvm.core.timeline import provision_lineage
    from lawvm.core.timeline_lineage import LineageBranchAmbiguityError
    addrs = [LegalAddress(path=(("section", lb),)) for lb in ("1", "2", "3")]
    vdates = {1: "2000-01-01", 2: "2001-01-01", 3: "2002-01-01", 4: "2003-01-01"}
    edates = {2: "2001-01-01", 3: "2002-01-01"}
    hist = [[(1, True), (2, True), (3, False)], [(2, False), (3, True), (4, True)],
            [(1, True), (3, True), (3, False), (4, False)]]
    assigns = [list(p) for p in itertools.permutations(range(3))] + [[0, 1, None]]
    dom = [(f, a, b) for f in edates for a in addrs for b in addrs]
    terms, unexpected, classes = [], [], {}
    for assign in assigns:
        timelines, tl_terms, vid, ids = {}, [], 0, {}
        for k, h in enumerate(assign):
            if h is None:
                continue
            vs, vterms = [], []
            for eff, has in hist[h]:
                vid += 1
                content = IRNode(kind=IRNodeKind.SECTION, label=str(k + 1), text=f"v{vid}") if has else None
                v = ProvisionVersion(effective=vdates[eff], content=content)
                ids[id(v)] = vid
                vs.append(v)
                vterms.append(f"lin.Ver{{{eff}n, {_bbool(has)}, {vid}n}}")
            timelines[addrs[k]] = ProvisionTimeline(address=addrs[k], versions=vs)
            tl_terms.append(f"lin.TL{{{_lin_path(addrs[k])}, {_blst(vterms)}}}")
        tls = _blst(tl_terms)
        for n in range(3):
            for seq in itertools.product(dom, repeat=n):
                evs, es = _lin_events(seq, edates)
                for start in addrs:
                    for as_of in (0, 1, 2, 3, 4):
                        try:
                            got = provision_lineage(timelines, start, migration_events=evs,
                                                    as_of_date=vdates.get(as_of, ""))
                            want = "lin.PLVers{" + (_blst([f"{ids[id(v)]}n" for v in got]) if got else "Nil{}") + "}"
                            key = "versions"
                        except LineageBranchAmbiguityError:
                            want, key = "lin.PLBranch{}", "branch"
                        except Exception as e:
                            unexpected.append((assign, seq, as_of, repr(e)[:80]))
                            continue
                        classes[key] = classes.get(key, 0) + 1
                        terms.append(f"pl_eq(lin.plin({_lin_path(start)}, {es}, {tls}, {as_of}n, 4n), {want})")
    ok, out_s = _bend_eval(_PL_DEFS + _bend_conj(terms, chunk=64))
    _report("provision_lineage_differential", ok and not unexpected and len(terms) == 36015,
            f"{len(terms)}/36015 (timelines, events, start, as_of) rows: model lin.plin == production "
            f"provision_lineage (version ids in order, or branch refusal) on all; classes={classes}; "
            f"unexpected={unexpected[:1]} ({out_s[:30] if ok else out_s[:300]})", fails)


_PL_DEFS = """def pl_eq(+a: lin.PL, +b: lin.PL) -> Bool:
  match a b:
    case lin.PLVers{+x} lin.PLVers{+y}:
      lin.leq(x, y)
    case lin.PLBranch{} lin.PLBranch{}:
      True{}
    case _ _:
      False{}
"""


def _bucket_check(IRNode, IRNodeKind, fails):
    """n-ary same-moment buckets with winner_op_id (bucket.bend) vs production
    order_ops with real SameMomentPrecedenceClaims.  Ops share one effective
    date and one target and are drawn from affecting act {"", A, B} x
    {REPEAL, REPLACE, INSERT} (9 ops); buckets are all lists of length 0..4
    (7381).  Each bucket is run with no claim and with one claim per winner
    act {A, B, C} (C is never a participant) x winner_op_id {absent, each op
    of the bucket}.  The claim names the detected conflicting acts, the
    date, the target and a recognized basis; production validation decides
    whether it binds.  Compared: the accepted op ids, in order."""
    import itertools
    from lawvm.core import cross_act_same_moment as X
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource, StructuralAction
    from lawvm.core.op_ordering import OrderingProfile, order_ops

    date, target = "2020-01-01", (("section", "1"),)
    acts = {"": 0, "act/A": 1, "act/B": 2}
    winners = {"act/A": 1, "act/B": 2, "act/C": 3}
    kinds = {StructuralAction.REPEAL: "tm.Repeal{}", StructuralAction.REPLACE: "tm.Replace{}",
             StructuralAction.INSERT: "tm.Other{}"}
    dom = list(itertools.product(acts, kinds))

    def mk(pos, a, k):
        payload = IRNode(kind=IRNodeKind.SECTION, label="9", text="p") if k is not StructuralAction.REPEAL else None
        return LegalOperation(op_id=f"o{pos + 1}", sequence=pos + 1, action=k, target=LegalAddress(path=target),
                              payload=payload, source=OperationSource(statute_id=a, effective=date))

    defs, terms, unexpected, classes = [], [], [], {}
    for n in range(5):
        for seq in itertools.product(dom, repeat=n):
            b = len(defs)
            ops = [mk(p, a, k) for p, (a, k) in enumerate(seq)]
            body = _blst([f"tm.Op{{{p + 1}n, 1n, 1n, {acts[a]}n, {kinds[k]}}}" for p, (a, k) in enumerate(seq)]) if seq else "Nil{}"
            defs.append(f"def bl{b}() -> +List<tm.Op>:\n  {body}\n")
            det = X.detected_same_moment_conflicts_from_ops(ops)
            claimed = det[0].conflicting_affecting_acts if det else ("act/A", "act/B")
            claims = [(None, 0, 0)] + [(wn, wc, wo) for wn, wc in winners.items() for wo in range(n + 1)]
            for wn, wc, wo in claims:
                pc = () if wn is None else (X.SameMomentPrecedenceClaim(
                    claim_id="c1", claim_kind=X.SAME_MOMENT_PRECEDENCE_CLAIM_KIND, effective_date=date,
                    affected_target=det[0].affected_target if det else str(LegalAddress(path=target)),
                    conflicting_affecting_acts=tuple(claimed), winner_affecting_act_id=wn,
                    winner_op_id=f"o{wo}" if wo else "", basis=X.BASIS_LATER_ENACTMENT),)
                try:
                    res = order_ops(ops, OrderingProfile(finder_kind_prefix="bend", precedence_claims=pc))
                    got = [int(op.op_id[1:]) for op in res.ops]
                except Exception as e:
                    unexpected.append((seq, wn, wo, repr(e)[:100]))
                    continue
                key = ("conflict" if det else "no_conflict") + (
                    "/withheld" if len(got) < n else "/reordered" if got != list(range(1, n + 1)) else "/in_order")
                classes[key] = classes.get(key, 0) + 1
                terms.append(f"nleq(bk.plan(bl{b}(), {wc}n, {wo}n), {_blst([f'{i}n' for i in got]) if got else 'Nil{}'})")
    src = _CUT_DEFS + "\n".join(defs) + "\n" + _bend_conj(terms, chunk=64)
    ok, out = _bend_eval(src)
    _report("bucket_winner_op_differential", ok and not unexpected and len(terms) == 115330,
            f"{len(terms)}/115330 (bucket, claim) rows over {len(defs)} buckets: model bk.plan == production "
            f"order_ops accepted order on all; classes={classes}; unexpected={unexpected[:1]} "
            f"({out[:30] if ok else out[:300]})", fails)


def _bucket_multi_check(IRNode, IRNodeKind, fails):
    """Several buckets, several claims and duplicate op ids (bk.mplan) vs
    production order_ops with real SameMomentPrecedenceClaims.

    Part 1, several buckets and claims: ops share one effective date, with
    target section 1/2 x affecting act {A, B} x {REPEAL, REPLACE, INSERT}
    (12 ops), in every list of length 0..3 (1885 lists), with unique op ids.
    Claim sets: none; every single claim (target x winner {A, B} x
    winner_op_id {absent, each op}, plus one claim per target naming the act
    set {A, C}); and every pair of the six winner_op_id-free claims (agreeing,
    disagreeing, and cross-bucket pairs).

    Part 2, duplicate and missing op ids: target section 1, lists of length
    2..3 of the six act x kind ops, with op-id patterns that repeat an id or
    leave it empty (id 0); claim sets none and one claim per winner {A, B} x
    winner_op_id {absent, each non-empty id}.  Production withholds every
    such op and every participant of its bucket (APPLY.OPERATION_IDENTITY_
    AMBIGUOUS); no claim reorders them.

    Compared: the accepted ops in order, as codes id * 100 + act * 10 + kind."""
    import itertools
    from lawvm.core import cross_act_same_moment as X
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource, StructuralAction
    from lawvm.core.op_ordering import OrderingProfile, order_ops

    date = "2020-01-01"
    targets = {1: (("section", "1"),), 2: (("section", "2"),)}
    acts = {1: "act/A", 2: "act/B", 3: "act/C"}
    kinds = {StructuralAction.REPEAL: (1, "tm.Repeal{}"), StructuralAction.REPLACE: (2, "tm.Replace{}"),
             StructuralAction.INSERT: (3, "tm.Other{}")}

    def mk(pos, oid, t, a, k):
        payload = IRNode(kind=IRNodeKind.SECTION, label="9", text="p") if k is not StructuralAction.REPEAL else None
        return LegalOperation(op_id=f"o{oid}" if oid else "", sequence=pos + 1, action=k,
                              target=LegalAddress(path=targets[t]),
                              payload=payload, source=OperationSource(statute_id=acts[a], effective=date))

    def code(op):
        a = {v: k for k, v in acts.items()}[op.source.statute_id]
        return (int(op.op_id[1:]) if op.op_id else 0) * 100 + a * 10 + kinds[op.action][0]

    def claim(i, t, cacts, w, wo):
        prod = X.SameMomentPrecedenceClaim(
            claim_id=f"c{i}", claim_kind=X.SAME_MOMENT_PRECEDENCE_CLAIM_KIND, effective_date=date,
            affected_target=str(targets[t]),
            conflicting_affecting_acts=tuple(acts[a] for a in cacts), winner_affecting_act_id=acts[w],
            winner_op_id=f"o{wo}" if wo else "", basis=X.BASIS_LATER_ENACTMENT)
        model = f"bk.Cl{{1n, {t}n, {_blst([f'{a}n' for a in cacts])}, {w}n, {wo}n}}"
        return prod, model

    rows = []
    dom1 = list(itertools.product(targets, (1, 2), kinds))
    free = [(t, (1, 2), w, 0) for t in targets for w in (1, 2)] + [(t, (1, 3), 1, 0) for t in targets]
    for n in range(4):
        for seq in itertools.product(dom1, repeat=n):
            ids = list(range(1, n + 1))
            singles = [(t, (1, 2), w, wo) for t in targets for w in (1, 2) for wo in [0] + ids] + \
                      [(t, (1, 3), 1, 0) for t in targets]
            sets = [[]] + [[c] for c in singles] + [list(p) for p in itertools.combinations(free, 2)]
            rows += [("multi", seq, ids, cs) for cs in sets]
    dom2 = list(itertools.product((1,), (1, 2), kinds))
    patterns = {2: [[1, 1], [0, 1], [0, 0]],
                3: [[1, 1, 2], [1, 2, 1], [2, 1, 1], [1, 1, 1], [0, 1, 2], [1, 2, 0]]}
    for n in (2, 3):
        for seq in itertools.product(dom2, repeat=n):
            for ids in patterns[n]:
                sets = [[]] + [[(1, (1, 2), w, wo)] for w in (1, 2) for wo in [0] + sorted(set(ids) - {0})]
                rows += [("dup_ids", seq, ids, cs) for cs in sets]

    defs, def_of, terms, unexpected, classes = [], {}, [], [], {}
    for part, seq, ids, cs in rows:
        key = (tuple(seq), tuple(ids))
        if key not in def_of:
            def_of[key] = len(defs)
            body = _blst([f"tm.Op{{{oid}n, 1n, {t}n, {a}n, {kinds[k][1]}}}"
                          for oid, (t, a, k) in zip(ids, seq)]) if seq else "Nil{}"
            defs.append(f"def ml{def_of[key]}() -> +List<tm.Op>:\n  {body}\n")
        ops = [mk(p, oid, t, a, k) for p, (oid, (t, a, k)) in enumerate(zip(ids, seq))]
        built = [claim(i, *c) for i, c in enumerate(cs)]
        try:
            res = order_ops(ops, OrderingProfile(finder_kind_prefix="bend",
                                                 precedence_claims=tuple(p for p, _ in built)))
            got = [code(op) for op in res.ops]
        except Exception as e:
            unexpected.append((part, seq, ids, cs, repr(e)[:100]))
            continue
        want = [code(op) for op in ops]
        kind = "withheld" if len(got) < len(ops) else "reordered" if got != want else "in_order"
        if part == "dup_ids":
            kind = "withheld_all" if not got else "withheld_some"
        classes[f"{part}/{kind}"] = classes.get(f"{part}/{kind}", 0) + 1
        cls = _blst([m for _, m in built]) if built else "Nil{}"
        terms.append(f"lin.leq(bk.mplan(ml{def_of[key]}(), {cls}), {_blst([f'{c}n' for c in got]) if got else 'Nil{}'})")
    src = "\n".join(defs) + "\n" + _bend_conj(terms, chunk=64)
    ok, out = _bend_eval(src)
    _report("bucket_multi_differential", ok and not unexpected and len(terms) == len(rows) == 72514,
            f"{len(terms)}/{len(rows)} (ops, claims) rows: model bk.mplan == production order_ops accepted "
            f"order on all; classes={classes}; unexpected={unexpected[:1]} ({out[:30] if ok else out[:300]})",
            fails)


_FR_CLASSES = {1: "agree", 2: "both_refuse", 3: "frame_dependent", 4: "prefix_over_refuses",
               5: "exact_over_refuses", 6: "branch", 9: "VIOLATION"}


def _fr_codes(address):
    """Step codes of a synthetic frame address: the label 1..3 (the level
    is the depth: every event is same-depth)."""
    return [int(lb) for _k, lb in address.path]


def _fr_code(address):
    return 10 + sum(c * 4 ** i for i, c in enumerate(_fr_codes(address)))


def _fr_path(address):
    return _blst([f"{c}n" for c in _fr_codes(address)])


def _fr_production(start, evs):
    """Production answers for one wave as fr.ocode codes: exact
    (core.timeline.current_address_from_migration_events) and prefix
    (core.timeline_lineage.current_address_with_prefix_migrations_from_events,
    no normalizer).  0 = LineageBranchAmbiguityError, 1 = LineageCycleError,
    2 = any other ValueError, else 10 + path code."""
    from lawvm.core.timeline import current_address_from_migration_events
    from lawvm.core.timeline_lineage import (LineageBranchAmbiguityError, LineageCycleError,
                                             current_address_with_prefix_migrations_from_events)
    out = []
    for fn in (current_address_from_migration_events, current_address_with_prefix_migrations_from_events):
        try:
            out.append(_fr_code(fn(start, evs)))
        except LineageBranchAmbiguityError:
            out.append(0)
        except LineageCycleError:
            out.append(1)
        except ValueError:
            out.append(2)
    return out


def _frame_rows():
    """The wave domain: same-depth renumbers on one date.
    A: chapter / chapter-section, labels 1..3 (90 events): every wave of 0..2
       distinct events, from chapter 1 and from chapter 1 / section 1.
    B: part / part-chapter / part-chapter-section, labels 1..2 (84 events):
       every wave of 0..2 distinct events, from part 1, 1/1 and 1/1/1.
    C: the B events, 4000 seeded (20261106) waves of 3 distinct events, from
       the same three starts.
    D: the pinned O13 wave (production prefix raises a bare ValueError).
    Labels are interchangeable in both resolvers, so starting at label 1 is
    without loss of generality."""
    import itertools
    import random
    from lawvm.core.ir import LegalAddress

    def addrs(kinds, labels):
        out = []
        for d in range(1, len(kinds) + 1):
            for lbs in itertools.product(labels, repeat=d):
                out.append(LegalAddress(path=tuple(zip(kinds[:d], lbs))))
        return out

    def events(kinds, labels):
        a = addrs(kinds, labels)
        return [(x, y) for x in a for y in a if len(x.path) == len(y.path)]

    rows = []
    ka, kb = ("chapter", "section"), ("part", "chapter", "section")
    ea, eb = events(ka, ("1", "2", "3")), events(kb, ("1", "2"))
    sa = [LegalAddress(path=tuple(zip(ka[:d], ("1",) * d))) for d in (1, 2)]
    sb = [LegalAddress(path=tuple(zip(kb[:d], ("1",) * d))) for d in (1, 2, 3)]
    for n in range(3):
        for w in itertools.combinations(ea, n):
            rows += [("A", w, s) for s in sa]
        for w in itertools.combinations(eb, n):
            rows += [("B", w, s) for s in sb]
    rng = random.Random(20261106)
    for _ in range(4000):
        w = tuple(rng.sample(eb, 3))
        rows += [("C", w, s) for s in sb]
    # D: pinned O13 witness -- the ancestor pass applies chapter 2/2 -> 1/2,
    # then part 2 -> 1 is no longer a prefix: production raises ValueError
    p = {lbs: LegalAddress(path=tuple(zip(kb, lbs))) for lbs in (("1", "1", "1"), ("2", "2", "1"), ("2", "2"),
                                                               ("1", "2"), ("2",), ("1",))}
    rows.append(("D", ((p[("1", "1", "1")], p[("2", "2", "1")]), (p[("2", "2")], p[("1", "2")]),
                       (p[("2",)], p[("1",)])), sb[2]))
    return rows


def _frame_check(fails):
    """Same-wave frames (frame.bend) vs production, on _frame_rows():
    fr.exact == production exact resolver and fr.prefix == production prefix
    resolver on every row, and the canonical resolver fr.canon satisfies the
    claim fr.cls on every row (class 9 = violation never occurs).  Controls:
    putting either production resolver in canon's place must violate the
    claim on some row.  Class counts are disclosed, not asserted."""
    import re
    from lawvm.core.provenance import MigrationEvent
    rows = _frame_rows()
    want, terms, unexpected = [], [], []
    for part, w, s in rows:
        evs = tuple(MigrationEvent(event_id=f"e{i}", kind="renumber", from_address=a, to_address=b,
                                   effective="2001-01-01") for i, (a, b) in enumerate(w))
        try:
            want.append(_fr_production(s, evs))
        except Exception as e:  # noqa: BLE001 - an unclassified production failure is reported
            unexpected.append((part, [(str(a), str(b)) for a, b in w], str(s), repr(e)[:80]))
            want.append(None)
        es = _blst([f"lin.Ev{{1n, {_fr_path(a)}, {_fr_path(b)}}}" for a, b in w]) if w else "Nil{}"
        terms.append((es, _fr_path(s)))
    # batches: one Bend run per 1500 rows (a longer result list overflows
    # the machine stack); inside a run, defs of 50 rows chained tail-first
    got, out, batch, chunk = [], "", 1500, 50
    for b0 in range(0, len(terms), batch):
        part_terms = terms[b0:b0 + batch]
        n_chunks = (len(part_terms) + chunk - 1) // chunk
        defs = [f"def k{n_chunks}() -> +List<Nat>:\n  Nil{{}}\n"]
        for i in reversed(range(n_chunks)):
            acc = f"k{i + 1}()"
            for es, s in reversed(part_terms[i * chunk:(i + 1) * chunk]):
                acc = f"fr.row({es}, {s}, 3n, {acc})"
            defs.append(f"def k{i}() -> +List<Nat>:\n  {acc}\n")
        _ok, out = _bend_eval("\n".join(defs) + "\ndef main() -> +List<Nat>:\n  k0()\n")
        line = next((ln for ln in out.splitlines() if ln.startswith("[")), "")
        vals = [int(x) for x in re.findall(r"(\d+)n", line)]
        if len(vals) != 6 * len(part_terms):
            break
        got += [vals[i:i + 6] for i in range(0, len(vals), 6)]
    complete = len(got) == len(rows) and not unexpected
    model_eq = complete and all(g[:2] == p for g, p in zip(got, want))
    classes, ctl_exact, ctl_prefix, by_part, viol = {}, 0, 0, {}, []
    refusals, both_answer_frame, witness, witness_valueerror, combos = {}, 0, [], [], {}
    for (part, w, s), g in zip(rows, got):
        name = _FR_CLASSES.get(g[3], f"?{g[3]}")
        if g[3] == 9:
            viol.append((part, [(str(a), str(b)) for a, b in w], str(s), g[:3]))
        classes[name] = classes.get(name, 0) + 1
        by_part[(part, name)] = by_part.get((part, name), 0) + 1
        ctl_exact += g[4] == 9
        ctl_prefix += g[5] == 9
        refusals[("exact", g[0])] = refusals.get(("exact", g[0]), 0) + (g[0] < 10)
        refusals[("prefix", g[1])] = refusals.get(("prefix", g[1]), 0) + (g[1] < 10)
        if g[3] != 1:
            how = ("exact:" + ("answers" if g[0] >= 10 else f"refuses{g[0]}") + ",prefix:"
                   + ("answers" if g[1] >= 10 else f"refuses{g[1]}") + "->" + name)
            combos[how] = combos.get(how, 0) + 1
        if g[3] == 3 and g[0] >= 10 and g[1] >= 10:
            both_answer_frame += 1
            if len(witness) < 2:
                witness.append((part, [(str(a), str(b)) for a, b in w], str(s)))
        if g[1] == 2 and len(witness_valueerror) < 1:
            witness_valueerror.append((part, [(str(a), str(b)) for a, b in w], str(s)))
    claim = complete and classes.get("VIOLATION", 0) == 0 and all(not k.startswith("?") for k in classes)
    _report("frame_canonical_differential",
            model_eq and claim and ctl_exact > 0 and ctl_prefix > 0 and len(rows) == 30906
            and refusals.get(("prefix", 2), 0) >= 1,
            f"{len(got)}/{len(rows)} single-wave rows: fr.exact == production exact and fr.prefix == "
            f"production prefix on all={model_eq}; canon claim holds on all={claim}; classes={classes}; "
            f"controls violate: exact-as-canon {ctl_exact}, prefix-as-canon {ctl_prefix}; "
            f"production refusals (0 branch, 1 cycle, 2 ValueError)="
            f"{ {f'{k[0]}:{k[1]}': v for k, v in sorted(refusals.items()) if v} }; "
            f"non-agree rows (exact, prefix -> canon class)={dict(sorted(combos.items()))}; "
            f"frame rows where both production resolvers answer, differently: {both_answer_frame} "
            f"e.g. {witness[:1]}; prefix ValueError e.g. {witness_valueerror}; "
            f"violations={viol[:3]}; unexpected={unexpected[:1]} ({out[:200] if not got else 'ok'})", fails)


def _rail_check(IRNode, IRNodeKind, fails):
    """Temporary activation and cessation (rail.bend) vs production
    timeline_selection.select_active_version_ex, exhaustive over timelines
    of a base permanent version B0 (day 0, no source), one temporary version
    T [e, x) from act T (1 <= e < x <= 5), and an optional later permanent
    version B1 at day b in 1..5 from act T (same source) or act P (an
    independent source): 10 x 11 timelines x query days 0..6 = 770 rows.
    Compared: absent, or which version is selected."""
    import datetime as dt
    from lawvm.core.ir import LegalAddress, OperationSource, ProvisionTimeline, ProvisionVersion
    from lawvm.core.timeline_selection import select_active_version_ex

    def day(n):
        return (dt.date(2020, 1, 1) + dt.timedelta(days=n)).isoformat()

    def node(t):
        return IRNode(kind=IRNodeKind.SECTION, label="1", text=t)

    srcs = {"act/T": 1, "act/P": 2}
    addr = LegalAddress(path=(("section", "1"),))
    terms, unexpected, classes = [], [], {}
    total = 0
    windows = [(e, x) for e in range(1, 5) for x in range(e + 1, 6)]
    later = [None] + [(b, s) for b in range(1, 6) for s in srcs]
    for e, x in windows:
        for b1 in later:
            vs = [ProvisionVersion(effective=day(0), content=node("b0")),
                  ProvisionVersion(effective=day(e), expires=day(x), variant_kind="temporary", content=node("t"),
                                   source=OperationSource(statute_id="act/T", effective=day(e)))]
            mv = ["rl.V{0n, 0n, 0n, False{}, 0n}", f"rl.V{{1n, {e}n, {x}n, True{{}}, 1n}}"]
            if b1 is not None:
                b, s = b1
                vs.append(ProvisionVersion(effective=day(b), content=node("b1"),
                                           source=OperationSource(statute_id=s, effective=day(b))))
                mv.append(f"rl.V{{2n, {b}n, 0n, False{{}}, {srcs[s]}n}}")
            tl = ProvisionTimeline(address=addr, versions=tuple(vs))
            for q in range(7):
                total += 1
                try:
                    res = select_active_version_ex(tl, day(q))
                except Exception as exc:
                    unexpected.append((e, x, b1, q, repr(exc)[:100]))
                    continue
                if res.selection_status == "absent":
                    code, key = 0, "absent"
                elif res.selection_status == "selected":
                    idx = [i for i, v in enumerate(vs) if v is res.version]
                    if len(idx) != 1:
                        unexpected.append((e, x, b1, q, "selected version is not a timeline member"))
                        continue
                    code, key = 2 + idx[0], ("b0", "t", "b1")[idx[0]]
                else:
                    unexpected.append((e, x, b1, q, res.selection_status))
                    continue
                classes[key] = classes.get(key, 0) + 1
                terms.append(f"Nat.is_eq(rl.rcode(rl.sel({_blst(mv)}, {q}n)), {code}n)")
    ok, out = _bend_eval(_bend_conj(terms, chunk=64))
    _report("temporary_rail_differential", ok and not unexpected and len(terms) == total == 770,
            f"{len(terms)}/{total} (timeline, query day) rows: model rl.sel == production "
            f"select_active_version_ex (absent / selected version) on all; selected={classes}; "
            f"unexpected={unexpected[:1]} ({out[:30] if ok else out[:300]})", fails)


# ---------------------------------------------------------------------------
# Address-closed legal-state value (legal_state.bend) vs the core owner
# lawvm.core.address_closed_legal_state and the selected-cut slot premise.
# ---------------------------------------------------------------------------

_LS_DEFS = """def lmiss(us: +List<Nat>, +es: +List<ls.Entry>) -> Bool:
  match us:
    case Nil{}:
      False{}
    case Con{+u, +t}:
      Nat.is_eq(ls.count(u, es), 0n) || lmiss(t, es)
def ldup(us: +List<Nat>, +es: +List<ls.Entry>) -> Bool:
  match us:
    case Nil{}:
      False{}
    case Con{+u, +t}:
      Nat.is_le(2n, ls.count(u, es)) || ldup(t, es)
"""

def _occupancy_check(fails):
    """Occupancy partition (ls.produced and its facets) vs production
    check_address_closed_profile / address_closed_profile_refusals, exhaustive
    over declared universes {a}, {a,b}, {a,b,c} (flat body loci) x every
    candidate locus sequence of length 0..4 over {a,b,c,d} (d is outside every
    universe) = 3 x 341 = 1023 rows.  Candidate loci are exact copies of the
    declared loci, so only population defects can fire.  V1 has positive
    occupancy only (NegativeOccupancyOutsideProfile), so every model entry is
    Pos; Neg/Unres entries have no production counterpart."""
    import itertools
    from lawvm.core import address_closed_legal_state as A

    ids = ["a", "b", "c", "d"]

    def locus(x):
        i = ids.index(x)
        return A.AddressClosedLocus(
            locus_id=f"body:{i}", compartment_id="body",
            parent=A.CompartmentParent(compartment_id="body"), sibling_order=i,
            occurrence_reference=f"occurrence:{x}",
            content=(A.AdmittedContentComponent(kind=A.AdmittedContentKind.TEXT, commitment=f"text-{x}"),))

    facet_of = {A.AddressClosedRefusalFacet.ABSENT_LOCUS: "missing",
                A.AddressClosedRefusalFacet.OUTSIDE_LOCUS: "stray",
                A.AddressClosedRefusalFacet.REPEATED_LOCUS: "duplicate"}
    terms, unexpected, classes = [], [], {}
    total = 0
    for n in (1, 2, 3):
        universe = ids[:n]
        profile = A.AddressClosedProfile(work_reference="w", expression_reference="w@fin",
                                         compartments=("body",), loci=tuple(locus(x) for x in universe))
        us = _blst([f"{ids.index(x)}n" for x in universe])
        for k in range(5):
            for seq in itertools.product(ids, repeat=k):
                total += 1
                try:
                    cand = A.AddressClosedCandidate(work_reference="w", expression_reference="w@fin",
                                                    compartments=("body",), loci=tuple(locus(x) for x in seq))
                    res = A.check_address_closed_profile(profile, cand)
                    refs = A.address_closed_profile_refusals(profile, cand)
                except Exception as e:
                    unexpected.append((universe, seq, repr(e)[:100]))
                    continue
                produced = type(res) is A.AddressClosedProfileCheckProduced
                facets = {r.facet for r in refs}
                if facets - set(facet_of) or produced == bool(refs):
                    unexpected.append((universe, seq, sorted(f.value for f in facets)))
                    continue
                if produced and [l.locus_id for l in res.state.loci] != [l.locus_id for l in profile.loci]:
                    unexpected.append((universe, seq, "produced state is not the declared population"))
                    continue
                got = {facet_of[f] for f in facets}
                key = "produced" if produced else "+".join(sorted(got))
                classes[key] = classes.get(key, 0) + 1
                es = _blst([f"ls.Entry{{{ids.index(x)}n, ls.Pos{{}}}}" for x in seq]) if seq else "Nil{}"
                terms.append(f"(beq(ls.produced({us}, {es}), {_bbool(produced)}) && "
                             f"beq(lmiss({us}, {es}), {_bbool('missing' in got)}) && "
                             f"beq(ls.closed({es}, {us}), {_bbool('stray' not in got)}) && "
                             f"beq(ldup({us}, {es}), {_bbool('duplicate' in got)}))")
    ok, out = _bend_eval(_LS_DEFS + _bend_conj(terms, chunk=64))
    _report("occupancy_partition_differential",
            ok and not unexpected and len(terms) == total == 1023,
            f"{len(terms)}/{total} (universe, candidate) rows: model ls.produced == production "
            f"check_address_closed_profile, and model missing/stray/duplicate == production "
            f"ABSENT_LOCUS/OUTSIDE_LOCUS/REPEATED_LOCUS on all; classes={classes}; "
            f"unexpected={unexpected[:1]} ({out[:30] if ok else out[:300]})", fails)


def _fragment_slot_check(IRNode, IRNodeKind, fails):
    """ls.fills vs the selected-cut slot premise: a value fills a request slot
    iff selected_legal_state_premise_prerequisites reports no
    BASE_SCOPE_MISMATCH.  Profiles {full work, body fragment} x slots
    {FULL_WORK, BODY_FRAGMENT}.  V1 has one fragment domain (the body), so the
    model domain is 0n on both sides; other domains are model-only."""
    from lawvm.core import address_closed_legal_state as A
    from lawvm.core import selected_legal_state_cut as S

    body = IRNode(kind=IRNodeKind.BODY, label=None, text="",
                  children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="x", children=()),))

    def close(scope, title, completeness):
        return A.close_address_closed_legal_state(A.AddressClosedForestInput(
            work_reference="w", expression_reference="w@fin", scope=scope, title=title, body=body,
            attachments=(), attachment_completeness=completeness, documentary=()))

    terms, obs, unexpected = [], [], []
    try:
        full = close(A.LegalStateScope.FULL_WORK, A.LegalTitleText(text="T"), A.AttachmentCompleteness.COMPLETE)
        frag = close(A.LegalStateScope.BODY_FRAGMENT, A.TitleNotEstablished(reason="r"),
                     A.AttachmentCompleteness.UNRESOLVED)
        as_full = close(A.LegalStateScope.FULL_WORK, A.TitleNotEstablished(reason="r"),
                        A.AttachmentCompleteness.UNRESOLVED)
        if type(full) is not A.AddressClosedClosureProduced or type(frag) is not A.AddressClosedClosureProduced:
            raise ValueError("closure did not produce the two profile values")
        # The fragment-shaped forest cannot be closed as a full work either.
        if type(as_full) is not A.AddressClosedClosureUnavailable:
            unexpected.append("fragment-shaped forest closed as FULL_WORK")
        profiles = {"full": (full.value, "ls.Full{}"), "fragment": (frag.value, "ls.Fragment{0n}")}
        slots = {"full": (A.LegalStateScope.FULL_WORK, "ls.FullSlot{}"),
                 "fragment": (A.LegalStateScope.BODY_FRAGMENT, "ls.FragmentSlot{0n}")}
        for pn, (value, mp) in profiles.items():
            base = S.CheckedBaseLegalState(value=value, origin_mode=S.BaseOriginMode.IMPORTED_SNAPSHOT,
                                           origin_root="bend-harness-asserted-origin")
            for sn, (scope, ms) in slots.items():
                pre = S.selected_legal_state_premise_prerequisites(
                    work_id="w", scope=scope, base=base, history=S.HistoryNotCompiled())
                if S.SelectedLegalStatePrerequisite.HISTORY_NOT_COMPILED not in pre:
                    unexpected.append((pn, sn, "history premise not reported"))
                fills = S.SelectedLegalStatePrerequisite.BASE_SCOPE_MISMATCH not in pre
                obs.append((pn, sn, fills))
                terms.append(f"beq(ls.fills({ms}, {mp}), {_bbool(fills)})")
    except Exception as e:
        unexpected.append(repr(e)[:120])
    ok, out = _bend_eval(_bend_conj(terms))
    want = [("full", "full", True), ("full", "fragment", False), ("fragment", "full", False),
            ("fragment", "fragment", True)]
    _report("fragment_slot_differential", ok and not unexpected and obs == want,
            f"(profile, slot, fills)={obs}: model ls.fills == production slot premise (no "
            f"BASE_SCOPE_MISMATCH) on all 4; the fragment-shaped forest is refused as FULL_WORK; "
            f"unexpected={unexpected[:1]} ({out[:30] if ok else out[:300]})", fails)


_CUT_DEFS = """def nleq(xs: List<Nat>, ys: List<Nat>) -> Bool:
  match xs ys:
    case Con{x, xt} Con{y, yt}:
      Nat.is_eq(x, y) && nleq(xt, yt)
    case Nil{} Nil{}:
      True{}
    case _ _:
      False{}
"""

def _cut_check(IRNode, IRNodeKind, fails):
    """Per-locus selection of the selected legal-state cut (cut.bend) vs
    production selected_legal_state_cut._select_locus AND its independent
    checker _check_locus, exhaustive over candidate lists of length 0..3 drawn
    from effective {2001, 2002, 2003} x {base role, complete snapshot,
    temporary snapshot} (9 candidates, 820 lists) x query instants
    {2000..2004} = 4100 rows.  Compared: the locus outcome and every
    candidate's disposition.  The two production functions are the owner's
    private per-locus relation (the same seam its own tests drive); the public
    entry needs a VerifiedTimelineCompilation the harness does not build."""
    import itertools
    from dataclasses import replace
    from lawvm.core import selected_legal_state_cut as S
    from lawvm.core.ir import LegalAddress, ProvisionVersion
    from lawvm.core.timeline_occurrence import TimelineProducedVersionOutputRole as Role

    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="base")
    kinds = {"base": ("True{}", "True{}"), "snap": ("True{}", "False{}"), "temp": ("False{}", "False{}")}
    dom = list(itertools.product((1, 2, 3), kinds))
    oc = {S.LocusOutcome.SELECTED_VERSION: 0, S.LocusOutcome.RETAIN_BASE_STATE: 1,
          S.LocusOutcome.WITHHELD_AMBIGUOUS: 2, S.LocusOutcome.UNAVAILABLE: 3}
    dc = {S.CandidateDisposition.INACTIVE_BEFORE_QUERY: 0, S.CandidateDisposition.UNAVAILABLE_FACT: 1,
          S.CandidateDisposition.ELIGIBLE_SELECTED: 2, S.CandidateDisposition.WITHHELD_CONFLICT: 3,
          S.CandidateDisposition.SUPERSEDED_BY_EXPLICIT_RELATION: 4}

    def cand(i, e, k):
        date = f"{2000 + e}-01-01"
        if k == "base":
            role, ver = Role.BASE_STRUCTURAL_SEED, ProvisionVersion(effective=date, content=node)
        else:
            role = Role.OPERATION_PRIMARY
            ver = ProvisionVersion(effective=date, content=replace(node, text=f"v{i}"),
                                   snapshot_ownership="complete_subtree",
                                   variant_kind="temporary" if k == "temp" else "permanent")
        return S._SubjectCandidate(output_occurrence_id=f"sha256:{i}", role=role, enriched=False, version=ver)

    terms, unexpected, classes = [], [], {}
    total = 0
    for k in range(4):
        for seq in itertools.product(dom, repeat=k):
            row = S._SubjectLocus(address=LegalAddress(path=(("section", "1"),)), state_locus="body:0",
                                  crosswalk_reasons=(), base_node=node, base_title=None,
                                  candidates=tuple(cand(i, e, kd) for i, (e, kd) in enumerate(seq)))
            cs = _blst([f"cut.Cand{{{e}n, {kinds[kd][0]}, {kinds[kd][1]}}}" for e, kd in seq]) if seq else "Nil{}"
            for q in range(5):
                total += 1
                instant = f"{2000 + q}-01-01"
                try:
                    sel, chk = S._select_locus(row, instant), S._check_locus(row, instant)
                except Exception as e:
                    unexpected.append((seq, q, repr(e)[:100]))
                    continue
                if sel != chk:
                    unexpected.append((seq, q, "selector != independent checker"))
                    continue
                o = oc[sel.outcome]
                ds = [dc[c.disposition] for c in sel.candidates]
                classes[sel.outcome.value] = classes.get(sel.outcome.value, 0) + 1
                dl = _blst([f"{d}n" for d in ds]) if ds else "Nil{}"
                terms.append(f"(Nat.is_eq(cut.ocode(cut.out({cs}, {q}n)), {o}n) && "
                             f"nleq(cut.dcodes(cut.at({cs}, {q}n)), {dl}))")
    ok, out = _bend_eval(_CUT_DEFS + _bend_conj(terms, chunk=64))
    _report("selected_cut_differential", ok and not unexpected and len(terms) == total == 4100,
            f"{len(terms)}/{total} (candidates, instant) rows: production _select_locus == "
            f"_check_locus, and model cut.out / cut.at == production locus outcome and every "
            f"candidate disposition on all; outcomes={classes}; unexpected={unexpected[:1]} "
            f"({out[:30] if ok else out[:300]})", fails)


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
    _replay_profile_check(IRNode, IRNodeKind, T, node, rt, fails)
    _lbl_plane_check(T, fails)
    _seam_derive_check(fails)
    _seam_apply_check(IRNode, IRNodeKind, fails)
    _seam_stale_check(IRNode, IRNodeKind, fails)
    _boundary_check(IRNode, IRNodeKind, T, fails)
    _move_check(IRNode, IRNodeKind, T, fails)
    _same_moment_check(IRNode, IRNodeKind, fails)
    _precedence_check(IRNode, IRNodeKind, fails)
    _query_check(IRNode, IRNodeKind, T, fails)
    _query_divergence_check(IRNode, IRNodeKind, T, fails)
    _commitment_check(IRNode, IRNodeKind, fails)
    _occupancy_check(fails)
    _fragment_slot_check(IRNode, IRNodeKind, fails)
    _cut_check(IRNode, IRNodeKind, fails)
    _rail_check(IRNode, IRNodeKind, fails)
    _insert_sorted_check(IRNode, IRNodeKind, T, fails)
    _lineage_check(fails)
    _lineage_prefix_check(fails)
    _provision_lineage_check(IRNode, IRNodeKind, fails)
    _bucket_check(IRNode, IRNodeKind, fails)
    _bucket_multi_check(IRNode, IRNodeKind, fails)
    _frame_check(fails)
    n = len(_cases(T, IRNode, IRNodeKind)) + 3 + 5 + 2 + 3 + 1 + 4 + 1 + 1 + 1 + 1 + 1 + 1 + 1 + 1 + 7
    negatives = 3          # bridge_adversarial, seam_derive_adversarial, query_index_adversarial
    divergences = 2        # bridge_divergence_ambiguous, query_index_traversal_divergence
    agree = n - divergences - negatives
    print(f"{n-len(fails)}/{n} checks passed "
          f"({agree} agreement, {divergences} disclosed divergences, {negatives} negative controls)")
    return 1 if fails else 0

if __name__ == "__main__":
    sys.exit(main())
