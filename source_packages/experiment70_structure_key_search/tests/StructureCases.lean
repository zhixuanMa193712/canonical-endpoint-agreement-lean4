/-
Test of the Exp70 structure key against the reference record, with Lean core only (no Mathlib).

`Reference` is the structural encoder of the Exp65 to Exp69 workers, which writes the record as a
string. The tactic `exp70_record "label"` prints, for the current goals, the reference string and
the Exp70 key as one JSON line. tests/test_exp70_lean.py runs this file and checks that two
recorded states have the same key exactly when they have the same reference string, and that the
named pairs below relate as expected.
-/
import Lean
import Exp70Structure

open Lean Meta Elab Tactic

namespace Reference

structure Renaming where
  emvars : List MVarId := []
  lmvars : List LMVarId := []
  lparams : List Name := []
  externalFVars : List FVarId := []
deriving Inhabited

abbrev EncodeM := StateT Renaming MetaM

private def indexOf? [BEq α] (needle : α) : List α → Option Nat
  | [] => none
  | x :: xs => if x == needle then some 0 else (indexOf? needle xs).map Nat.succ

private def sexp (tag : String) (parts : List String) : String :=
  "(" ++ tag ++ (if parts.isEmpty then "" else " " ++ String.intercalate " " parts) ++ ")"

private def q (s : String) : String := reprStr s

private def binder : BinderInfo → String
  | .default => "explicit"
  | .implicit => "implicit"
  | .strictImplicit => "strictImplicit"
  | .instImplicit => "instImplicit"

private def localKind : LocalDeclKind → String
  | .default => "default"
  | .implDetail => "implDetail"
  | .auxDecl => "auxDecl"

private def metaKind : MetavarKind → String
  | .natural => "natural"
  | .synthetic => "synthetic"
  | .syntheticOpaque => "syntheticOpaque"

private def levelMVarNumber (id : LMVarId) : EncodeM Nat := do
  let s ← get
  match indexOf? id s.lmvars with
  | some i => pure i
  | none =>
    let i := s.lmvars.length
    set { s with lmvars := s.lmvars ++ [id] }
    pure i

private def levelParamNumber (id : Name) : EncodeM Nat := do
  let s ← get
  match indexOf? id s.lparams with
  | some i => pure i
  | none =>
    let i := s.lparams.length
    set { s with lparams := s.lparams ++ [id] }
    pure i

private partial def encodeLevel : Level → EncodeM String
  | .zero => pure "L0"
  | .succ x => return sexp "LS" [← encodeLevel x]
  | .max x y => return sexp "LMAX" [← encodeLevel x, ← encodeLevel y]
  | .imax x y => return sexp "LIMAX" [← encodeLevel x, ← encodeLevel y]
  | .param n => return sexp "LP" [toString (← levelParamNumber n)]
  | .mvar id => do
    let assigned? ← getLevelMVarAssignment? id
    match assigned? with
    | some value => encodeLevel value
    | none => return sexp "LM" [toString (← levelMVarNumber id)]

private def encodeFVar (locals : List FVarId) (id : FVarId) : EncodeM String := do
  match indexOf? id locals with
  | some i => return "L" ++ toString i
  | none =>
    let s ← get
    match indexOf? id s.externalFVars with
    | some i => return "X" ++ toString i
    | none =>
      let i := s.externalFVars.length
      set { s with externalFVars := s.externalFVars ++ [id] }
      return "X" ++ toString i

private partial def encodeExpr (locals : List FVarId) (e : Expr) : EncodeM String := do
  match e with
  | .bvar i => return sexp "B" [toString i]
  | .fvar id => return sexp "F" [← encodeFVar locals id]
  | .mvar id =>
    let assigned? ← getExprMVarAssignment? id
    match assigned? with
    | some value => encodeExpr locals value
    | none =>
      let s ← get
      match indexOf? id s.emvars with
      | some i => return sexp "MREF" [toString i]
      | none =>
        let i := s.emvars.length
        set { s with emvars := s.emvars ++ [id] }
        let mctx ← getMCtx
        match mctx.findDecl? id with
        | none => return sexp "M" [toString i, "missing"]
        | some md =>
          let allowed ← md.lctx.getFVarIds.toList.mapM (encodeFVar locals)
          let instances ← md.localInstances.toList.mapM fun inst => do
            return sexp "INSTANCE" [q inst.className.toString, ← encodeExpr locals inst.fvar]
          let ty ← encodeExpr locals md.type
          return sexp "M" [toString i, metaKind md.kind, toString md.lctx.size,
            toString md.numScopeArgs, sexp "MCTX" allowed, sexp "MINST" instances, ty]
  | .sort u => return sexp "SORT" [← encodeLevel u]
  | .const n us => return sexp "CONST" [q n.toString, sexp "LEVELS" (← us.mapM encodeLevel)]
  | .app f a => return sexp "APP" [← encodeExpr locals f, ← encodeExpr locals a]
  | .lam _ ty body bi => return sexp "LAM" [binder bi, ← encodeExpr locals ty, ← encodeExpr locals body]
  | .forallE _ ty body bi => return sexp "FORALL" [binder bi, ← encodeExpr locals ty, ← encodeExpr locals body]
  | .letE _ ty value body nondep => return sexp "LET" [toString nondep,
      ← encodeExpr locals ty, ← encodeExpr locals value, ← encodeExpr locals body]
  | .lit lit => return sexp "LIT" [q (reprStr lit)]
  | .mdata _ body => encodeExpr locals body
  | .proj n i body => return sexp "PROJ" [q n.toString, toString i, ← encodeExpr locals body]

private def registered (md : MetavarDecl) (id : FVarId) : Bool :=
  md.localInstances.any fun inst =>
    match inst.fvar with
    | .fvar other => other == id
    | _ => false

private def encodeLocal (md : MetavarDecl) (locals : List FVarId)
    (decl : LocalDecl) : EncodeM String := do
  match decl with
  | .cdecl _ id _ ty bi kind =>
    return sexp "LOCAL" ["cdecl", ← encodeFVar locals id, binder bi, localKind kind,
      toString (registered md id), ← encodeExpr locals ty]
  | .ldecl _ id _ ty value nondep kind =>
    return sexp "LOCAL" ["ldecl", ← encodeFVar locals id, localKind kind,
      toString nondep, toString (registered md id), ← encodeExpr locals ty,
      ← encodeExpr locals value]

private def encodeGoal (id : MVarId) : EncodeM String := do
  let mctx ← getMCtx
  match mctx.findDecl? id with
  | none => return sexp "GOAL" ["missing"]
  | some md =>
    let locals := md.lctx.getFVarIds.toList
    let declarations ← md.lctx.foldlM (init := ([] : List String)) fun out decl => do
      return out ++ [← encodeLocal md locals decl]
    let instances ← md.localInstances.toList.mapM fun inst => do
      return sexp "INSTANCE" [q inst.className.toString, ← encodeExpr locals inst.fvar]
    let target ← encodeExpr locals md.type
    return sexp "GOAL" [metaKind md.kind, toString md.numScopeArgs,
      sexp "INSTANCES" instances, sexp "LOCALS" declarations, sexp "TARGET" [target]]

def encodeM (goals : List MVarId) : MetaM String := do
  let action : EncodeM (List String) := goals.mapM encodeGoal
  let result ← action.run {}
  return sexp "STATE" [sexp "GOALS" result.1]

end Reference

/-- Print the reference record and the Exp70 key of the current goals. The Meta state is saved
before and compared after, to check that neither encoder changes it. -/
elab "exp70_record " label:str : tactic => do
  let goals ← getUnsolvedGoals
  let before ← getMCtx
  let reference ← Reference.encodeM goals
  let (key, visited) ← Exp70.Structure.encode goals
  let (key2, _) ← Exp70.Structure.encode goals
  let after ← getMCtx
  let count {α β : Type} [BEq α] [Hashable α] (m : PersistentHashMap α β) : Nat :=
    m.foldl (fun n _ _ => n + 1) 0
  let unchanged := count before.decls == count after.decls
    && count before.eAssignment == count after.eAssignment
    && count before.lAssignment == count after.lAssignment && before.mvarCounter == after.mvarCounter
  let text ← goals.mapM fun g => do return toString (← Meta.ppGoal g)
  IO.println ("EXP70REC " ++ (Json.mkObj [("label", label.getString), ("reference", reference),
    ("key", key), ("stable", key == key2), ("unchanged", unchanged), ("visited", visited),
    ("text", "\n\n".intercalate text)]).compress)

set_option linter.unusedVariables false

-- 1. Names of hypotheses do not enter the structure; the text differs.
example (p q : Prop) : p → q → p := by
  intro h
  exp70_record "names/h"
  exact fun _ => h
example (p q : Prop) : p → q → p := by
  intro x
  exp70_record "names/x"
  exact fun _ => x
example (p q : Prop) : p → q → p := by
  intro
  exp70_record "names/inaccessible"
  rename_i a
  exact fun _ => a

-- 2. let and have give the same printed hypothesis kind only up to `:=`; the structure differs.
example (n : Nat) : n + 0 = n := by
  have k : Nat := 7
  exp70_record "binding/have"
  rfl
example (n : Nat) : n + 0 = n := by
  let k : Nat := 7
  exp70_record "binding/let"
  rfl

-- 3. Same text, different terms: a numeral through OfNat and as a raw literal.
example : (2 : Nat) = 2 := by
  exp70_record "numeral/ofnat"
  rfl
example : (2 : Nat) = 2 := by
  show (nat_lit 2 : Nat) = 2
  exp70_record "numeral/raw"
  rfl

-- 4. Different routes to the same state, and a route that changes the context.
example (a b : Nat) (h : a = b) (p : Nat → Prop) (hp : p b) : p a := by
  rw [h]
  exp70_record "route/rw"
  exact hp
example (a b : Nat) (h : a = b) (p : Nat → Prop) (hp : p b) : p a := by
  simp only [h]
  exp70_record "route/simp_only"
  exact hp
example (a b : Nat) (h : a = b) (p : Nat → Prop) (hp : p b) : p a := by
  subst h
  exp70_record "route/subst"
  exact hp

-- 5. Order of goals matters; so does the number of goals.
example (p q : Prop) (hp : p) (hq : q) : p ∧ q := by
  constructor
  exp70_record "goals/two"
  · exact hp
  · exact hq
example (p q : Prop) (hp : p) (hq : q) : p ∧ q := by
  refine ⟨?_, ?_⟩
  exp70_record "goals/two_refine"
  · exact hp
  · exact hq
example (p q : Prop) (hp : p) (hq : q) : p ∧ q := by
  constructor
  rotate_left
  exp70_record "goals/two_rotated"
  · exact hq
  · exact hp
example (p q : Prop) (hp : p) (hq : q) : p ∧ q := by
  constructor
  · exact hp
  exp70_record "goals/one_left"
  exact hq

-- 6. Unassigned metavariables shared between goals.
example : ∃ n : Nat, n = 3 ∧ n + 0 = 3 := by
  refine ⟨?n, ?a, ?b⟩
  exp70_record "mvars/three"
  case n => exact 3
  · rfl
  · rfl
example : ∃ n : Nat, n = 3 ∧ n + 0 = 3 := by
  apply Exists.intro
  constructor
  exp70_record "mvars/apply"
  · rfl
  · rfl
example : ∃ n : Nat, n = 3 ∧ n + 0 = 3 := by
  refine ⟨3, ?_, ?_⟩
  exp70_record "mvars/assigned"
  · rfl
  · rfl

-- 7. Universe polymorphism and instances.
example {α : Type u} [Inhabited α] (xs : List α) : xs ++ [] = xs := by
  exp70_record "univ/start"
  simp
example {α : Type u} [Inhabited α] (xs : List α) : xs ++ [] = xs := by
  induction xs with
  | nil =>
    exp70_record "univ/nil"
    rfl
  | cons x xs ih =>
    exp70_record "univ/cons"
    simp
example {α : Type u} [Inhabited α] (xs : List α) : xs ++ [] = xs := by
  cases xs with
  | nil =>
    exp70_record "univ/cases_nil"
    rfl
  | cons y ys =>
    exp70_record "univ/cases_cons"
    simp

-- 8. Binder information and bound names under a quantifier.
example : ∀ n : Nat, n = n := by
  exp70_record "binder/n"
  intro n; rfl
example : ∀ m : Nat, m = m := by
  exp70_record "binder/m"
  intro m; rfl
example : ∀ {n : Nat}, n = n := by
  exp70_record "binder/implicit"
  intro n; rfl

-- 9. Reverting and clearing.
example (a b : Nat) (h : a = b) (k : b = a) : a = b := by
  clear k
  exp70_record "context/cleared"
  exact h
example (a b : Nat) (h : a = b) : a = b := by
  exp70_record "context/never_there"
  exact h
example (a b : Nat) (h : a = b) : a = b := by
  revert h
  exp70_record "context/reverted"
  exact id

-- 10. A larger term with repeated subterms (exercises the memo table).
example (f : Nat → Nat) (x : Nat) :
    f (f (f x + f x) + f (f x + f x)) + f (f (f x + f x) + f (f x + f x)) =
    f (f (f x + f x) + f (f x + f x)) + f (f (f x + f x) + f (f x + f x)) := by
  exp70_record "large/a"
  rfl
example (g : Nat → Nat) (y : Nat) :
    g (g (g y + g y) + g (g y + g y)) + g (g (g y + g y) + g (g y + g y)) =
    g (g (g y + g y) + g (g y + g y)) + g (g (g y + g y) + g (g y + g y)) := by
  exp70_record "large/renamed"
  rfl
example (f : Nat → Nat) (x : Nat) :
    f (f (f x + f x) + f (f x + f x)) + f (f (f x + f x) + f (f x + f x)) =
    f (f (f x + f x) + f (f x + f x)) + f (f (f x + f x) + f (f x + x)) := by
  exp70_record "large/one_leaf_differs"
  sorry

-- 11. Metadata and the same goal after `show`.
example (a : Nat) : a = a := by
  show a = a
  exp70_record "mdata/show"
  rfl
example (a : Nat) : a = a := by
  exp70_record "mdata/plain"
  rfl

-- 12. Local instances.
example (α : Type) (inst : Inhabited α) : Nonempty α := by
  exp70_record "instance/hypothesis"
  exact ⟨default⟩
example (α : Type) [Inhabited α] : Nonempty α := by
  exp70_record "instance/bracket"
  exact ⟨default⟩
