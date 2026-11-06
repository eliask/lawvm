# ============================================================================
# Migration lineage waves (EXPERIMENTAL — NO PRODUCTION AUTHORITY).
# Transcribes src/lawvm/core/timeline_lineage.py::lineage_segments as used by
# core/timeline.py::current_address_from_migration_events (AGENTS §1.6):
#
#   * every effective date is one wave, ordered by date; events after the
#     query date are ignored;
#   * an event applies when its source is a prefix of the address held
#     BEFORE the wave; the successor replaces that prefix by the event's
#     destination (a chapter renumber carries its sections);
#   * a same-date chain A -> B, B -> C leaves the occupant of A at B (no
#     sequential application inside a wave);
#   * two same-wave successors that disagree are a branch residual
#     (LBranch), never an event-order choice;
#   * a later wave continues from the address reached so far.
#
# Addresses are paths of Nat step codes (facets, ordinals and compartments
# are not modeled).  Dates are Nat codes >= 1; as_of 0n means no query date.
# The walk visits dates 1..days.
#
# provision_lineage (timeline_lineage.provision_lineage) is transcribed
# below: the occupancy windows of the lineage clip each address's versions.
# ============================================================================

import Base

type Ev is Data:
  Ev{eff: Nat, src: +List<Nat>, dst: +List<Nat>}

type Succ is Data:
  SNone{}
  SOne{a: +List<Nat>}
  SBranch{}

type Loc is Data:
  LAt{a: +List<Nat>}
  LBranch{}

def leq(xs: +List<Nat>, ys: +List<Nat>) -> Bool:
  match xs ys:
    case Con{+x, +xt} Con{+y, +yt}:
      Nat.is_eq(x, y) && leq(xt, yt)
    case Nil{} Nil{}:
      True{}
    case Nil{} Con{+y, +yt}:
      False{}
    case Con{+x, +xt} Nil{}:
      False{}

# xs is a prefix of ys
def is_pre(xs: +List<Nat>, ys: +List<Nat>) -> Bool:
  match xs ys:
    case Con{+x, +xt} Con{+y, +yt}:
      Nat.is_eq(x, y) && is_pre(xt, yt)
    case Nil{} Nil{}:
      True{}
    case Nil{} Con{+y, +yt}:
      True{}
    case Con{+x, +xt} Nil{}:
      False{}

# ys without its first len(xs) steps
def drop_pre(xs: +List<Nat>, ys: +List<Nat>) -> +List<Nat>:
  match xs ys:
    case Con{+x, +xt} Con{+y, +yt}:
      drop_pre(xt, yt)
    case Nil{} Nil{}:
      Nil{}
    case Nil{} Con{+y, +yt}:
      Con{y, yt}
    case Con{+x, +xt} Nil{}:
      Nil{}

def app(xs: +List<Nat>, +ys: +List<Nat>) -> +List<Nat>:
  match xs:
    case Nil{}:
      ys
    case Con{+x, +t}:
      Con{x, app(t, ys)}

# replace_address_prefix: the destination followed by the descendant suffix
def rebase(+f: +List<Nat>, +t: +List<Nat>, +cur: +List<Nat>) -> +List<Nat>:
  app(t, drop_pre(f, cur))

def succ.same(e: Bool, +b: +List<Nat>) -> Succ:
  match e:
    case True{}:
      SOne{b}
    case False{}:
      SBranch{}

def succ.add(+s: Succ, +a: +List<Nat>) -> Succ:
  match s:
    case SNone{}:
      SOne{a}
    case SOne{+b}:
      succ.same(leq(a, b), b)
    case SBranch{}:
      SBranch{}

def in_window(+eff: Nat, +as_of: Nat) -> Bool:
  Nat.is_eq(as_of, 0n) || Nat.is_le(eff, as_of)

# does the event move the address cur in wave d?
def hits(+e: Ev, +cur: +List<Nat>, +d: Nat, +as_of: Nat) -> Bool:
  match e:
    case Ev{+f, +s, +t}:
      ((Nat.is_eq(f, d) && in_window(f, as_of)) && is_pre(s, cur)) && Bool.not(leq(rebase(s, t, cur), cur))

def wave.step(h: Bool, +acc: Succ, +e: Ev, +cur: +List<Nat>) -> Succ:
  match h:
    case True{}:
      match e:
        case Ev{+f, +s, +t}:
          succ.add(acc, rebase(s, t, cur))
    case False{}:
      acc

def wave.go(es: +List<Ev>, +cur: +List<Nat>, +d: Nat, +as_of: Nat, +acc: Succ) -> Succ:
  match es:
    case Nil{}:
      acc
    case Con{+e, +t}:
      wave.go(t, cur, d, as_of, wave.step(hits(e, cur, d, as_of), acc, e, cur))

# successors of cur in the wave of date d
def wave(+es: +List<Ev>, +cur: +List<Nat>, +d: Nat, +as_of: Nat) -> Succ:
  wave.go(es, cur, d, as_of, SNone{})

# the location after one wave: no successor keeps the address, one
# successor moves it, a branch is a residual that later waves keep
def toloc(+s: Succ, +cur: +List<Nat>) -> Loc:
  match s:
    case SNone{}:
      LAt{cur}
    case SOne{+a}:
      LAt{a}
    case SBranch{}:
      LBranch{}

def adv(+l: Loc, +es: +List<Ev>, +d: Nat, +as_of: Nat) -> Loc:
  match l:
    case LAt{+cur}:
      toloc(wave(es, cur, d, as_of), cur)
    case LBranch{}:
      LBranch{}

# visit n more dates starting at d
def walk(+n: Nat, +d: Nat, +l: Loc, +es: +List<Ev>, +as_of: Nat) -> Loc:
  match n:
    case 0n:
      l
    case 1n+k:
      walk(k, (1n + d : Nat), adv(l, es, d, as_of), es, as_of)

# the address the occupant of `start` holds after waves 1..days
def lineage(+start: +List<Nat>, +es: +List<Ev>, +as_of: Nat, +days: Nat) -> Loc:
  walk(days, 1n, LAt{start}, es, as_of)

def pcode(+p: +List<Nat>) -> Nat:
  match p:
    case Nil{}:
      0n
    case Con{+x, +t}:
      (x + (100n * pcode(t) : Nat) : Nat)

def lcode(+l: Loc) -> Nat:
  match l:
    case LAt{+a}:
      (1n + pcode(a) : Nat)
    case LBranch{}:
      0n

# ---------------------------------------------------------------------------
# provision_lineage: occupancy windows.  A window is an address with the date
# of the migration that entered it (0n: the original address) and the date of
# the migration that left it (0n: still occupied).  A version belongs to its
# window when it is dated through as_of, not before the incoming migration,
# and before the outgoing migration; a version dated on the outgoing date
# belongs only when it carries no content (a repeal at the move date).
# ---------------------------------------------------------------------------

type Ver is Data:
  Ver{eff: Nat, content: Bool, id: Nat}

type TL is Data:
  TL{a: +List<Nat>, vs: +List<Ver>}

type Win is Data:
  Win{a: +List<Nat>, inc: Nat, out: Nat}

type Segs is Data:
  SegAt{ws: +List<Win>}
  SegBranch{}

# the windows after a wave: the open window (a, inc) is closed at d when the
# wave moves the occupant
def segs.toloc(+s: Succ, +a: +List<Nat>, +inc: Nat, +d: Nat, +done: +List<Win>) -> Segs:
  match s:
    case SNone{}:
      SegAt{Con{Win{a, inc, 0n}, done}}
    case SOne{+b}:
      SegAt{Con{Win{b, d, 0n}, Con{Win{a, inc, d}, done}}}
    case SBranch{}:
      SegBranch{}

# the open window is the head of ws (most recent first)
def segs.adv(+l: Segs, +es: +List<Ev>, +d: Nat, +as_of: Nat) -> Segs:
  match l:
    case SegAt{+ws}:
      match ws:
        case Con{+w, +rest}:
          match w:
            case Win{+a, +inc, +out}:
              segs.toloc(wave(es, a, d, as_of), a, inc, d, rest)
        case Nil{}:
          SegAt{Nil{}}
    case SegBranch{}:
      SegBranch{}

def segs.walk(+n: Nat, +d: Nat, +l: Segs, +es: +List<Ev>, +as_of: Nat) -> Segs:
  match n:
    case 0n:
      l
    case 1n+k:
      segs.walk(k, (1n + d : Nat), segs.adv(l, es, d, as_of), es, as_of)

def wrev.go(ws: +List<Win>, +acc: +List<Win>) -> +List<Win>:
  match ws:
    case Nil{}:
      acc
    case Con{+w, +t}:
      wrev.go(t, Con{w, acc})

def belongs(+v: Ver, +inc: Nat, +out: Nat, +as_of: Nat) -> Bool:
  match v:
    case Ver{+e, +c, +i}:
      ((Nat.is_eq(as_of, 0n) || Nat.is_le(e, as_of)) && (Nat.is_eq(inc, 0n) || Nat.is_le(inc, e))) &&
        (Nat.is_eq(out, 0n) || (Bool.not(Nat.is_le(out, e)) || (Nat.is_eq(out, e) && Bool.not(c))))

def vids.go(b: Bool, +i: Nat, +r: +List<Nat>) -> +List<Nat>:
  match b:
    case True{}:
      Con{i, r}
    case False{}:
      r

def vids(vs: +List<Ver>, +inc: Nat, +out: Nat, +as_of: Nat) -> +List<Nat>:
  match vs:
    case Nil{}:
      Nil{}
    case Con{+v, +t}:
      match v:
        case Ver{+e, +c, +i}:
          vids.go(belongs(Ver{e, c, i}, inc, out, as_of), i, vids(t, inc, out, as_of))

def tl_pick(e: Bool, +vs: +List<Ver>, +r: +List<Ver>) -> +List<Ver>:
  match e:
    case True{}:
      vs
    case False{}:
      r

def tl_of(tls: +List<TL>, +a: +List<Nat>) -> +List<Ver>:
  match tls:
    case Nil{}:
      Nil{}
    case Con{+x, +t}:
      match x:
        case TL{+b, +vs}:
          tl_pick(leq(b, a), vs, tl_of(t, a))

def napp(xs: +List<Nat>, +ys: +List<Nat>) -> +List<Nat>:
  match xs:
    case Nil{}:
      ys
    case Con{+x, +t}:
      Con{x, napp(t, ys)}

def win_vids(ws: +List<Win>, +tls: +List<TL>, +as_of: Nat) -> +List<Nat>:
  match ws:
    case Nil{}:
      Nil{}
    case Con{+w, +t}:
      match w:
        case Win{+a, +inc, +out}:
          napp(vids(tl_of(tls, a), inc, out, as_of), win_vids(t, tls, as_of))

type PL is Data:
  PLVers{ids: +List<Nat>}
  PLBranch{}

def plin.of(+s: Segs, +tls: +List<TL>, +as_of: Nat) -> PL:
  match s:
    case SegAt{+ws}:
      PLVers{win_vids(wrev.go(ws, Nil{}), tls, as_of)}
    case SegBranch{}:
      PLBranch{}

# the version ids of the provision first at `start`, oldest window first
def plin(+start: +List<Nat>, +es: +List<Ev>, +tls: +List<TL>, +as_of: Nat, +days: Nat) -> PL:
  plin.of(segs.walk(days, 1n, SegAt{Con{Win{start, 0n, 0n}, Nil{}}}, es, as_of), tls, as_of)
