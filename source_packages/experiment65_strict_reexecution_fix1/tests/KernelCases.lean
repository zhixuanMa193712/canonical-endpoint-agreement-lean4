import Lean

/-!
Kernel-check cases of the measurement program, version 2 (correction fix1).

Every measured step closes its goal. The kernel accepts the proofs in `kc_let`
(a `let` in the local context), `kc_have` (a `have` with a stated type),
`kc_dec` and `kc_dec_let` (a goal that is data) and `kc_univ_header` (a
universe metavariable of an auto-bound implicit, inside the theorem header).
Version 1 of the program rejected all five. `kc_intro` is a control that both
versions accept. The steps `kc_bad_close` and `kc_univ_close` assign terms that
a declaration may not have: an ill-typed proof, and a proof with a universe
metavariable that its type does not have. Both versions reject them.
-/

open Lean Elab Tactic in
elab "kc_bad_close" : tactic => do
  let g ← getMainGoal
  g.assign (mkConst ``True.intro)
  replaceMainGoal []

open Lean Elab Tactic in
elab "kc_univ_close" : tactic => do
  let g ← getMainGoal
  let u ← Meta.mkFreshLevelMVar
  g.assign (mkApp (mkLambda `x .default (mkSort u) (mkConst ``True.intro)) (mkConst ``PUnit [u]))
  replaceMainGoal []

theorem kc_let (a : Nat) : a + 0 = a := by
  let b := a
  have hb : b = a := rfl
  omega

theorem kc_have (a : Nat) : a + 0 = a := by
  have h : a = a := rfl
  omega

theorem kc_intro (p : Prop) (hp : p) : ∀ n : Nat, n = n → p := by
  intro n hn
  exact hp

theorem kc_dec (n : Nat) : n = n := by
  have key : Decidable (n = n) := by
    exact instDecidableEqNat n n
  rfl

theorem kc_dec_let (n : Nat) : n = n := by
  let m := n
  have key : Decidable (m = n) := by
    exact instDecidableEqNat m n
  rfl

theorem kc_univ_header (xs : List α) (i n : Nat) (h : i < n) :
    (⟨i, by omega⟩ : Fin (n + xs.length)).val = i := by
  rfl

theorem kc_bad (a : Nat) : a = a + 1 := by
  kc_bad_close

theorem kc_bad_let (a : Nat) : a = a + 1 := by
  let b := a
  kc_bad_close

theorem kc_bad_data (n : Nat) : n = n := by
  have key : Decidable (n = n) := by
    kc_bad_close
  rfl

theorem kc_univ_proof (n : Nat) : True := by
  kc_univ_close
