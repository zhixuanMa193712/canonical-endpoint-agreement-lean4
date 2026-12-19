/-
Test cases of the Exp69 continuation mode (core Lean only).
The marked tactic of each theorem is the root; the test runner executes other branches there
and continuations from the states they reach.
-/

-- Hypothesis names: `intro x y` and `intro a b` agree structurally but not textually.
theorem cc_names (p q : Prop) : p → q → p := by
  intro x y
  exact x

-- Instance paths: the two `show` branches print like the goal but carry other instances.
theorem cc_instances (a b : Nat) : a + b = b + a := by
  omega

-- Case tags and several goals: `constructor` names the goals, `refine` does not.
theorem cc_goals (p q : Prop) (hp : p) (hq : q) : p ∧ q := by
  constructor
  · exact hp
  · exact hq

-- A goal that is data, closed by a continuation (kernel check of a definition).
def cc_data (n : Nat) : Nat × Nat := by
  constructor
  · exact n
  · exact n + 1

-- Order: the same branch with its continuations in the opposite order must record the same
-- outcomes (fix1); the runner checks this for every case.
theorem cc_order : ∃ n : Nat, n + 0 = n := by
  exact ⟨0, rfl⟩
