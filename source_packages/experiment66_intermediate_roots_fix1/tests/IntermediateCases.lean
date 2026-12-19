theorem three_steps (p q : Prop) (hp : p) (hq : q) : p ∧ q := by
  constructor
  exact hp
  exact hq

theorem with_bullets (p q : Prop) (hp : p) (hq : q) : p ∧ q := by
  constructor
  · exact hp
  · exact hq

theorem repeated_step (p q : Prop) (hp : p) (hq : q) : p ∧ q := by
  constructor <;> assumption

theorem nested_have (n : Nat) : n + 0 = n := by
  have h : n = n := by
    rfl
  simp

theorem term_mode (n : Nat) : n = n ∧ True := ⟨by rfl, by trivial⟩

theorem incomplete (n : Nat) : n + 1 > 0 := by
  intro
  sorry

def not_a_theorem : Nat := by
  exact 3

theorem long_proof (a b : Nat) (h : a = b) : b = a := by
  have h1 : a = b := h
  have h2 : b = a := h1.symm
  have h3 : a = a := rfl
  have h4 : b = b := rfl
  have h5 : True := trivial
  exact h2

theorem with_separators (p q : Prop) (hp : p) (hq : q) : p ∧ q := by
  constructor; exact hp; exact hq

theorem with_rewrite (a b : Nat) (h : a = b) (h2 : b = 0) : a = 0 := by
  have h3 : a = a := rfl
  rw [h, h2]
