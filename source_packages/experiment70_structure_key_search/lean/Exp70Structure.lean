/-
Experiment 70: the structure key of a tactic state, for Lean v4.10.0-rc1.

This is the structural record of Exp49 (schema exp49-strict-goal-structure-v1), as implemented in
the workers of Exp65 to Exp69 for Lean v4.27.0, with one change of form: instead of writing the
record as a string, the same tree is hashed node by node. Two states get the same key exactly when
their records are equal, up to collisions of the hash (two independent 64-bit streams).

What the record holds, for each goal in order:
* the kind of the goal metavariable and its number of scope arguments;
* the registered local instances (class name and term);
* every local declaration in context order: cdecl or ldecl, its position, binder information
  (cdecl), kind, the nonDep flag (ldecl), whether it is a registered local instance, its type and,
  for an ldecl, its value;
* the target.

What it does not hold: the user names of hypotheses, bound-variable names, case tags, metadata
nodes, and the identities of free variables and metavariables. Free variables are named by their
position in the goal's context; unassigned metavariables and universe parameters and metavariables
are numbered by first occurrence; assigned metavariables are replaced by their assignments;
delayed assignments are not followed.

The encoder only reads the metavariable context. It creates no free variable, no metavariable and
no declaration, so it does not change the state it describes.

Limits. The encoder runs in Lean's interpreter, whose stack is finite, and a tactic has a time
limit. A state with an expression nested deeper than `maxDepth`, or with more than `maxVisited`
expression nodes to visit, gets no key: the encoder throws an ordinary exception, which the REPL
reports in place of the key.
-/
import Lean

open Lean Meta

namespace Exp70.Structure

/-- Two independent 64-bit hash streams. -/
structure H where
  a : UInt64
  b : UInt64
deriving Inhabited, BEq

namespace H

@[inline] def leaf (s : String) : H := ⟨hash s, hash ("exp70/b#" ++ s)⟩

/-- Order-sensitive combination; the two streams combine their arguments in different orders. -/
@[inline] def mix (x y : H) : H := ⟨mixHash x.a y.a, mixHash y.b (mixHash x.b 0x9e3779b97f4a7c15)⟩

@[inline] def nat (n : Nat) : H := leaf (toString n)

def toKey (h : H) : String :=
  let hex (v : UInt64) : String :=
    let digits := (Nat.toDigits 16 v.toNat)
    String.mk (List.replicate (16 - digits.length) '0' ++ digits)
  "exp70-structure-v1:" ++ hex h.a ++ hex h.b

end H

/-- A tree node: a tag, the number of children and the children in order. -/
def node (tag : String) (parts : List H) : H :=
  let start := H.mix (H.leaf ("(" ++ tag)) (H.nat parts.length)
  H.mix (parts.foldl H.mix start) (H.leaf ")")

/-- Key of the memo table: equality that does not ignore binder annotations. It is at least as
fine as the encoding (which ignores binder names and metadata), so sharing entries is sound. -/
structure ExprKey where
  e : Expr

instance : BEq ExprKey := ⟨fun x y => x.e.equal y.e⟩
instance : Hashable ExprKey := ⟨fun x => x.e.hash⟩

structure Renaming where
  emvars : Array MVarId := #[]
  lmvars : Array LMVarId := #[]
  lparams : Array Name := #[]
  externalFVars : Array FVarId := #[]
  /-- Positions of the free variables of the goal being encoded. -/
  locals : HashMap FVarId Nat := {}
  /-- Hashes of subterms without metavariables, valid for the goal being encoded. -/
  memo : HashMap ExprKey H := {}
  /-- Number of expression nodes visited (descriptive). -/
  visited : Nat := 0

abbrev EncodeM := StateT Renaming MetaM

/-- Deepest nesting of an expression that is encoded. In the REPL of LeanDojo on Lean v4.10.0-rc1
with an 8 MB stack, the interpreter ran out of stack between 2200 and 2500 levels. -/
def maxDepth : Nat := 1000

/-- Largest number of expression nodes visited for one state. -/
def maxVisited : Nat := 200000

private def indexOf? [BEq α] (needle : α) (xs : Array α) : Option Nat := Id.run do
  let mut i := 0
  for x in xs do
    if x == needle then return some i
    i := i + 1
  return none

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
    set { s with lmvars := s.lmvars.push id }
    pure s.lmvars.size

private def levelParamNumber (id : Name) : EncodeM Nat := do
  let s ← get
  match indexOf? id s.lparams with
  | some i => pure i
  | none =>
    set { s with lparams := s.lparams.push id }
    pure s.lparams.size

private partial def encodeLevel : Level → EncodeM H
  | .zero => pure (H.leaf "L0")
  | .succ x => return node "LS" [← encodeLevel x]
  | .max x y => return node "LMAX" [← encodeLevel x, ← encodeLevel y]
  | .imax x y => return node "LIMAX" [← encodeLevel x, ← encodeLevel y]
  | .param n => return node "LP" [H.nat (← levelParamNumber n)]
  | .mvar id => do
    match (← getLevelMVarAssignment? id) with
    | some value => encodeLevel value
    | none => return node "LM" [H.nat (← levelMVarNumber id)]

private def encodeFVar (id : FVarId) : EncodeM H := do
  let s ← get
  match s.locals.find? id with
  | some i => return H.leaf ("L" ++ toString i)
  | none =>
    match indexOf? id s.externalFVars with
    | some i => return H.leaf ("X" ++ toString i)
    | none =>
      set { s with externalFVars := s.externalFVars.push id }
      return H.leaf ("X" ++ toString s.externalFVars.size)

private partial def encodeExpr (e : Expr) (depth : Nat := 0) : EncodeM H := do
  -- A subterm without metavariables has the same record wherever it occurs in one goal.
  let cacheable := !e.hasMVar
  if cacheable then
    if let some h := (← get).memo.find? ⟨e⟩ then return h
  if depth > maxDepth then
    throwError "exp70: an expression is nested deeper than {maxDepth}"
  let visited := (← get).visited + 1
  if visited > maxVisited then
    throwError "exp70: more than {maxVisited} expression nodes"
  modify fun s => { s with visited := visited }
  let d := depth + 1
  let h ← match e with
    | .bvar i => pure (node "B" [H.nat i])
    | .fvar id => do pure (node "F" [← encodeFVar id])
    | .mvar id => do
      match (← getExprMVarAssignment? id) with
      | some value => encodeExpr value d
      | none =>
        let s ← get
        match indexOf? id s.emvars with
        | some i => pure (node "MREF" [H.nat i])
        | none =>
          let i := s.emvars.size
          set { s with emvars := s.emvars.push id }
          match (← getMCtx).findDecl? id with
          | none => pure (node "M" [H.nat i, H.leaf "missing"])
          | some md =>
            let allowed ← md.lctx.getFVarIds.toList.mapM encodeFVar
            let instances ← md.localInstances.toList.mapM fun inst => do
              return node "INSTANCE" [H.leaf (reprStr inst.className.toString), ← encodeExpr inst.fvar d]
            let ty ← encodeExpr md.type d
            pure (node "M" [H.nat i, H.leaf (metaKind md.kind), H.nat md.lctx.size,
              H.nat md.numScopeArgs, node "MCTX" allowed, node "MINST" instances, ty])
    | .sort u => do pure (node "SORT" [← encodeLevel u])
    | .const n us => do
      pure (node "CONST" [H.leaf (reprStr n.toString), node "LEVELS" (← us.mapM encodeLevel)])
    | .app f a => do pure (node "APP" [← encodeExpr f d, ← encodeExpr a d])
    | .lam _ ty body bi => do
      pure (node "LAM" [H.leaf (binder bi), ← encodeExpr ty d, ← encodeExpr body d])
    | .forallE _ ty body bi => do
      pure (node "FORALL" [H.leaf (binder bi), ← encodeExpr ty d, ← encodeExpr body d])
    | .letE _ ty value body nondep => do
      pure (node "LET" [H.leaf (toString nondep), ← encodeExpr ty d, ← encodeExpr value d,
        ← encodeExpr body d])
    | .lit lit => pure (node "LIT" [H.leaf (reprStr lit)])
    | .mdata _ body => encodeExpr body d
    | .proj n i body => do
      pure (node "PROJ" [H.leaf (reprStr n.toString), H.nat i, ← encodeExpr body d])
  if cacheable then
    modify fun s => { s with memo := s.memo.insert ⟨e⟩ h }
  return h

private def registered (md : MetavarDecl) (id : FVarId) : Bool :=
  md.localInstances.any fun inst =>
    match inst.fvar with
    | .fvar other => other == id
    | _ => false

private def encodeLocal (md : MetavarDecl) (decl : LocalDecl) : EncodeM H := do
  match decl with
  | .cdecl _ id _ ty bi kind =>
    return node "LOCAL" [H.leaf "cdecl", ← encodeFVar id, H.leaf (binder bi), H.leaf (localKind kind),
      H.leaf (toString (registered md id)), ← encodeExpr ty]
  | .ldecl _ id _ ty value nondep kind =>
    return node "LOCAL" [H.leaf "ldecl", ← encodeFVar id, H.leaf (localKind kind),
      H.leaf (toString nondep), H.leaf (toString (registered md id)), ← encodeExpr ty,
      ← encodeExpr value]

private def encodeGoal (id : MVarId) : EncodeM H := do
  match (← getMCtx).findDecl? id with
  | none => return node "GOAL" [H.leaf "missing"]
  | some md =>
    -- positions and memo table belong to this goal
    let mut positions : HashMap FVarId Nat := {}
    let mut i := 0
    for fvar in md.lctx.getFVarIds do
      positions := positions.insert fvar i
      i := i + 1
    modify fun s => { s with locals := positions, memo := {} }
    let mut declarations : Array H := #[]
    for decl in md.lctx do
      declarations := declarations.push (← encodeLocal md decl)
    let instances ← md.localInstances.toList.mapM fun inst => do
      return node "INSTANCE" [H.leaf (reprStr inst.className.toString), ← encodeExpr inst.fvar]
    let target ← encodeExpr md.type
    return node "GOAL" [H.leaf (metaKind md.kind), H.nat md.numScopeArgs,
      node "INSTANCES" instances, node "LOCALS" declarations.toList, node "TARGET" [target]]

/-- The structure key of a list of goals and the number of expression nodes visited. -/
def encode (goals : List MVarId) : MetaM (String × Nat) := do
  let action : EncodeM (List H) := goals.mapM encodeGoal
  let (parts, state) ← action.run {}
  return ((node "STATE" [node "GOALS" parts]).toKey, state.visited)

end Exp70.Structure
