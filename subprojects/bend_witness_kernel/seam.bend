# ============================================================================
# Transition protocol model (EXPERIMENTAL — NO PRODUCTION AUTHORITY)
#
# Models the adoption decision of src/lawvm/core/apply_seam.py::apply_op and
# the outcome projection src/lawvm/core/operation_calculus.py::
# derive_operation_outcome over the kernel's immutable trees:
#
#   bind against the immediate prestate -> execute in isolation (the
#   candidate tree) -> check the actual footprint (kernel.diff +
#   kernel.partition against the declared allowed prefixes) -> adopt the
#   state and its outcome together, or keep the prestate.
#
# Representation map (declared boundaries):
#   materializer result      -> cand (tree), mca (claimed applied),
#                               failed (ApplyFailure + recover=skip), noop
#                               (NoOpRecord present)
#   region metric            -> kernel.diff (IR path diff); candidate_write =
#                               diff nonempty (production: identity-pruned diff)
#   boundary_mode            -> Mode; only "block" rejects (off/observe adopt)
#   invariant_rejection_codes-> one Bool: nonempty.  Modeled codes:
#                               mutation_boundary_violation (block only),
#                               materializer_claim_contradiction,
#                               failed_materializer_mutation,
#                               declared_noop_contradiction.
#   NOT modeled (assumed non-blocking): occupancy, phase-local admission,
#   footprint_mode, closure_mode block, receipt-totality rollback, the
#   rewrite recovery branch, raise recovery.  The differential harness
#   exercises real apply_op only inside this declared profile.
#   seam_bound (prestate binding) is MODEL-ONLY: production apply_op binds by
#   construction (the materializer receives base_state) and has no stale
#   candidate entry point.
# ============================================================================

import Base
import ./kernel.bend as kernel

type Rec is Data:
  NotInvoked{}
  RSkipped{}
  Rewritten{}

# Outcome disposition.  Invalid = production OperationOutcome refuses the
# combination (rejected without any typed residual raises ValueError).
type Disp is Data:
  Applied{}
  DeclaredNoop{}
  RejectedD{}
  Invalid{}

type Sub is Data:
  SLanded{}
  SRecovery{}
  SNoop{}
  SSkipped{}
  SFailed{}
  SInvariant{}
  SUncheckable{}

type Mode is Data:
  MOff{}
  MObserve{}
  MBlock{}

type SOut is Data:
  SOut{state: kernel.Tree, landed: Bool, disp: Disp}

def rec_nv(+r: Rec) -> Bool:
  match r:
    case NotInvoked{}:
      True{}
    case RSkipped{}:
      False{}
    case Rewritten{}:
      False{}

def rec_rw(+r: Rec) -> Bool:
  match r:
    case Rewritten{}:
      True{}
    case NotInvoked{}:
      False{}
    case RSkipped{}:
      False{}

def is_applied(+d: Disp) -> Bool:
  match d:
    case Applied{}:
      True{}
    case _:
      False{}

def is_noop(+d: Disp) -> Bool:
  match d:
    case DeclaredNoop{}:
      True{}
    case _:
      False{}

def is_invalid(+d: Disp) -> Bool:
  match d:
    case Invalid{}:
      True{}
    case _:
      False{}

def is_block(+m: Mode) -> Bool:
  match m:
    case MBlock{}:
      True{}
    case _:
      False{}

# ---------------------------------------------------------------------------
# derive_operation_outcome (pure projection over seam facts)
#   conflict = noop && (cw || lw || mca)
#   APPLIED       <- lw && !conflict && !codes
#   DECLARED_NOOP <- !cw && !lw && !codes && !fcw && rec==not_invoked
#                    && noop && !conflict
#   REJECTED      <- otherwise; subtype fcw > skipped > (codes|conflict)
#                    > uncheckable.  A rejected outcome with no typed
#                    residual is refused (Invalid).
# ---------------------------------------------------------------------------

def d.landed(noop: Bool, codes: Bool) -> Disp:
  match noop:
    case True{}:
      RejectedD{}
    case False{}:
      match codes:
        case True{}:
          RejectedD{}
        case False{}:
          Applied{}

# lw == False: conflict = noop && (cw || mca).
def d.nb(noop: Bool, +cw: Bool, +mca: Bool, +fcw: Bool, +codes: Bool, +rec: Rec) -> Bool:
  match noop:
    case False{}:
      False{}
    case True{}:
      rec_nv(rec) && (Bool.not(cw) && (Bool.not(mca) && (Bool.not(fcw) && Bool.not(codes))))

# rejected with no typed residual (identity, codes, recovery, conflict,
# uncheckable all absent): only the failed-candidate subtype can be empty.
def d.inv(+fcw: Bool, +idr: Bool, +codes: Bool, +rec: Rec, +noop: Bool, +cw: Bool, +mca: Bool) -> Bool:
  rec_nv(rec) && (fcw && (Bool.not(idr) && (Bool.not(codes) && Bool.not(noop && (cw || mca)))))

def d.unl(nb: Bool, inv: Bool) -> Disp:
  match nb:
    case True{}:
      DeclaredNoop{}
    case False{}:
      match inv:
        case True{}:
          Invalid{}
        case False{}:
          RejectedD{}

def derive_disp(lw: Bool, +cw: Bool, +mca: Bool, +fcw: Bool, +codes: Bool, +rec: Rec, +noop: Bool, +idr: Bool) -> Disp:
  match lw:
    case True{}:
      d.landed(noop, codes)
    case False{}:
      d.unl(d.nb(noop, cw, mca, fcw, codes, rec), d.inv(fcw, idr, codes, rec, noop, cw, mca))

def d.rej_sub(fcw: Bool, +rec: Rec, +ic: Bool) -> Sub:
  match fcw:
    case True{}:
      SFailed{}
    case False{}:
      match rec:
        case RSkipped{}:
          SSkipped{}
        case _:
          match ic:
            case True{}:
              SInvariant{}
            case False{}:
              SUncheckable{}

def d.sub_l2(rej: Bool, +fcw: Bool, +rec: Rec) -> Sub:
  match rej:
    case False{}:
      match rec:
        case Rewritten{}:
          SRecovery{}
        case _:
          SLanded{}
    case True{}:
      d.rej_sub(fcw, rec, True{})

def d.sub_unl(nb: Bool, +fcw: Bool, +rec: Rec, +ic: Bool) -> Sub:
  match nb:
    case True{}:
      SNoop{}
    case False{}:
      d.rej_sub(fcw, rec, ic)

def derive_sub(lw: Bool, +cw: Bool, +mca: Bool, +fcw: Bool, +codes: Bool, +rec: Rec, +noop: Bool) -> Sub:
  match lw:
    case True{}:
      d.sub_l2(noop || codes, fcw, rec)
    case False{}:
      d.sub_unl(d.nb(noop, cw, mca, fcw, codes, rec), fcw, rec, codes || (noop && (cw || mca)))

# ---------------------------------------------------------------------------
# apply_op adoption decision
# ---------------------------------------------------------------------------

def seam.cw(+b: kernel.Tree, +cand: kernel.Tree) -> Bool:
  Bool.not(kernel.paths_empty(kernel.diff(b, cand)))

def seam.viol(+b: kernel.Tree, +cand: kernel.Tree, +al: +List<kernel.Path()>) -> Bool:
  Bool.not(kernel.paths_empty(kernel.ppart.un(kernel.partition(kernel.diff(b, cand), al))))

# invariant_rejection_codes nonempty (unfailed path):
#   declared_noop_contradiction | mutation_boundary_violation (block) |
#   materializer_claim_contradiction (cw && !mca)
def seam.codes(+blk: Bool, +cw: Bool, +viol: Bool, +mca: Bool, +noop: Bool) -> Bool:
  (noop && (cw || mca)) || ((blk && (cw && viol)) || (cw && Bool.not(mca)))

# failed + recover=skip: the candidate is normalized to the prestate;
# fcw = the failed candidate wrote; codes = failed_materializer_mutation
# (declared_noop_contradiction adds nothing new: noop && fcw implies fcw).
def seam.failed(+fcw: Bool, +b: kernel.Tree, +noop: Bool) -> SOut:
  SOut{b, False{}, derive_disp(False{}, False{}, False{}, fcw, fcw, RSkipped{}, noop, False{})}

# cw && noop false: landed = !codes.
def seam.decide(c: Bool, +b: kernel.Tree, +cand: kernel.Tree, +mca: Bool) -> SOut:
  match c:
    case True{}:
      SOut{b, False{}, derive_disp(False{}, True{}, mca, False{}, True{}, NotInvoked{}, False{}, False{})}
    case False{}:
      SOut{cand, True{}, derive_disp(True{}, True{}, mca, False{}, False{}, NotInvoked{}, False{}, False{})}

def seam.run(+cw: Bool, +noop: Bool, +blk: Bool, +viol: Bool, +mca: Bool, +b: kernel.Tree, +cand: kernel.Tree) -> SOut:
  match cw:
    case False{}:
      SOut{b, False{}, derive_disp(False{}, False{}, mca, False{}, seam.codes(blk, False{}, viol, mca, noop), NotInvoked{}, noop, False{})}
    case True{}:
      match noop:
        case True{}:
          SOut{b, False{}, derive_disp(False{}, True{}, mca, False{}, seam.codes(blk, True{}, viol, mca, True{}), NotInvoked{}, True{}, False{})}
        case False{}:
          seam.decide(seam.codes(blk, True{}, viol, mca, False{}), b, cand, mca)

def seam(+m: Mode, +b: kernel.Tree, +al: +List<kernel.Path()>, +cand: kernel.Tree, +mca: Bool, failed: Bool, +noop: Bool) -> SOut:
  match failed:
    case True{}:
      seam.failed(seam.cw(b, cand), b, noop)
    case False{}:
      seam.run(seam.cw(b, cand), noop, is_block(m), seam.viol(b, cand, al), mca, b, cand)

# MODEL-ONLY prestate binding: a candidate computed against `pre` is only
# considered when pre is the immediate current state; otherwise the attempt
# is rejected without adoption.
def seam_bound.go(fresh: Bool, +m: Mode, +b: kernel.Tree, +al: +List<kernel.Path()>, +cand: kernel.Tree, +mca: Bool, +failed: Bool, +noop: Bool) -> SOut:
  match fresh:
    case True{}:
      seam(m, b, al, cand, mca, failed, noop)
    case False{}:
      SOut{b, False{}, RejectedD{}}

def seam_bound(+m: Mode, +b: kernel.Tree, +al: +List<kernel.Path()>, +pre: kernel.Tree, +cand: kernel.Tree, +mca: Bool, +failed: Bool, +noop: Bool) -> SOut:
  seam_bound.go(kernel.node_eq(pre, b), m, b, al, cand, mca, failed, noop)

def sout.state(+o: SOut) -> kernel.Tree:
  match o:
    case SOut{+s, +l, +d}:
      s

def sout.landed(+o: SOut) -> Bool:
  match o:
    case SOut{+s, +l, +d}:
      l

def sout.disp(+o: SOut) -> Disp:
  match o:
    case SOut{+s, +l, +d}:
      d

def disp_code(+d: Disp) -> Nat:
  match d:
    case Applied{}:
      0n
    case DeclaredNoop{}:
      1n
    case RejectedD{}:
      2n
    case Invalid{}:
      3n

def sub_code(+s: Sub) -> Nat:
  match s:
    case SLanded{}:
      0n
    case SRecovery{}:
      1n
    case SNoop{}:
      2n
    case SSkipped{}:
      3n
    case SFailed{}:
      4n
    case SInvariant{}:
      5n
    case SUncheckable{}:
      6n
