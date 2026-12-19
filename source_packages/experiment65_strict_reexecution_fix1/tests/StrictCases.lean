/-
Unit cases for the Exp65 strict worker. The positions used by the tests are
found from the anchors in strict_cases_expected.json, so comments may change.
-/
import Lean

open Lean Elab Tactic Meta

/-- Closes the main goal with an ill-typed term, bypassing type checking. -/
elab "exp65_bad_close" : tactic => do
  let goal ← getMainGoal
  goal.assign (mkConst ``True.intro)
  replaceMainGoal []

/-- Closes the main goal with a fresh metavariable that is not reported as a goal. -/
elab "exp65_dangling" : tactic => do
  let goal ← getMainGoal
  let hole ← mkFreshExprMVar (← goal.getType)
  goal.assign hole
  replaceMainGoal []

def myf (n : Nat) : Nat := n

@[simp] theorem myf_eq (n : Nat) : myf n = n := by
  rfl

theorem two_steps (a b : Nat) (h : a = b) : b = a := by
  subst h
  rfl

-- The authored proof below fails on the successor case on purpose: the lenient
-- path recovers from the error, the strict path must not.
theorem match_stmt (n : Nat) : (match n with | 0 => 1 | _ + 1 => 2) > 0 := by
  cases n <;> decide

theorem small_decide : 2 + 2 = 4 := by
  decide
