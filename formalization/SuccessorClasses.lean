import Weaker

/- Section 2.5 and Appendix A.1. External successor classes and Theorem 3. -/
namespace FirstProof.SuccessorClasses
open Weak
variable {S T K B : Type} (m : Model S T K) (π : K → B)

def externalClass (p : S) (b : B) : Prop :=
  b ≠ π (m.key p) ∧ ∃ u, Edge m p u ∧ π (m.key u) = b

theorem transfer_iff : Transfer m π ↔
    (∀ p q, π (m.key p) = π (m.key q) → m.complete p = m.complete q) ∧
    (∀ p q, π (m.key p) = π (m.key q) → ∀ b,
      externalClass m π p b ↔ externalClass m π q b) := by
  constructor
  · intro law
    have forward : ∀ p q, π (m.key p) = π (m.key q) → ∀ b,
        externalClass m π p b → externalClass m π q b := by
      rintro p q eq _ ⟨ne,u,edge,rfl⟩
      have ne' : π (m.key u) ≠ π (m.key q) := fun h => ne (h.trans eq.symm)
      exact ⟨ne',(law.move q p eq.symm u edge).resolve_left ne'⟩
    exact ⟨law.done,fun p q e b => ⟨forward p q e b,forward q p e.symm b⟩⟩
  · rintro ⟨done,ext⟩
    refine ⟨done,?_⟩
    intro p q e u edge
    by_cases h : π (m.key u) = π (m.key p)
    · exact .inl h
    · exact .inr (((ext p q e _).mpr ⟨fun f => h (f.trans e.symm),u,edge,rfl⟩).2)

-- Local variant of the theorem 2 premise: only actual candidates matter.
theorem local_idle_transfer
    (done : ∀ p q, m.key p = m.key q → m.complete p = m.complete q)
    (order : ∀ p q, m.key p = m.key q → m.candidates p = m.candidates q)
    (safe : ∀ p q, m.key p = m.key q → ∀ t ∈ m.candidates q,
      match m.step p t, m.step q t with
      | none, none => True
      | some u, some v => m.key u = m.key v
      | some u, none => m.key u = m.key p
      | none, some v => m.key v = m.key q) : Transfer m id := by
  refine ⟨done,?_⟩
  rintro p q eq v ⟨t,ht,hv⟩
  have h := safe p q eq t ht
  rw [hv] at h
  cases e : m.step p t with
  | none =>
    rw [e] at h
    exact .inl (Eq.trans h (Eq.symm eq))
  | some w =>
    rw [e] at h
    exact .inr ⟨w,⟨t,by rw [order p q eq]; exact ht,e⟩,h⟩

/-- Theorem 3. The two hypotheses are precisely completion agreement and
    equality of sets of reachable classes other than the source class. -/
theorem theorem3 [DecidableEq K]
    (done : ∀ p q, π (m.key p) = π (m.key q) → m.complete p = m.complete q)
    (same : ∀ p q, π (m.key p) = π (m.key q) → ∀ b,
      externalClass m π p b ↔ externalClass m π q b)
    (s : S) (budget : Budget) (r : Result S T)
    (win : search m .full budget s = some r) :
    Certified m s budget r ∧ Guarantee m s budget r .sibling ∧
      Guarantee m s budget r .global :=
  conclusion m π ((transfer_iff m π).mpr ⟨done,same⟩) s budget r win

theorem theorem3_limits [DecidableEq K]
    (done : ∀ p q, π (m.key p) = π (m.key q) → m.complete p = m.complete q)
    (same : ∀ p q, π (m.key p) = π (m.key q) → ∀ b,
      externalClass m π p b ↔ externalClass m π q b)
    (s : S) (lim : Limits) (r : Result S T) (win : Finds m .full s lim r) :
    ∃ a g, Finds m .sibling s lim a ∧ Finds m .global s lim g ∧
      Preserves a r ∧ Preserves g r :=
  weak_limits m π ((transfer_iff m π).mpr ⟨done,same⟩) s lim r win

#print axioms theorem3
#print axioms theorem3_limits

inductive U where
  | root | a | b | g
  deriving DecidableEq
open U

def tiny : Model U Bool U where
  key z := match z with | b => a | _ => z
  complete z := z == g
  candidates z := match z with
    | root | b => [false,true]
    | a => [true]
    | g => []
  step z t := match z with
    | root => some (if t then b else a)
    | a => if t then some g else none
    | b => if t then none else some g
    | g => none

theorem transfers : Transfer tiny id := by
  constructor
  · intro p q eq; cases p <;> cases q <;> first | contradiction | rfl
  · intro p q eq v e
    by_cases h : p = q
    · subst q; exact .inr ⟨v,e,rfl⟩
    · obtain ⟨t,_,hv⟩ := e
      cases p <;> cases q <;> try contradiction
      all_goals cases t <;> try contradiction
      all_goals
        change some g = some v at hv
        cases hv
        first
        | exact .inr ⟨g,⟨true,by decide,rfl⟩,rfl⟩
        | exact .inr ⟨g,⟨false,by decide,rfl⟩,rfl⟩

theorem separation : Transfer tiny id ∧ ¬ IdleSafe tiny ∧
    tiny.candidates a ≠ tiny.candidates b ∧ ¬ SoundKey tiny tiny.key := by
  refine ⟨transfers,?_,by decide,?_⟩
  · intro h
    have eq : g = a := h a b rfl true
    contradiction
  · intro h
    obtain ⟨_,law,ab⟩ := h a b rfl
    have eq : 1 = 2 := law.len a b ab
    contradiction

theorem tinyWin : ∃ r, search tiny .full ⟨2,2,3⟩ root = some r ∧
    Guarantee tiny root ⟨2,2,3⟩ r .sibling ∧ Guarantee tiny root ⟨2,2,3⟩ r .global := by
  let r : Result U Bool := ⟨⟨g,[false,true],[0,0]⟩,2,3⟩
  have win : search tiny .full ⟨2,2,3⟩ root = some r := rfl
  exact ⟨r,win,(conclusion tiny id transfers root _ r win).2⟩
#print axioms transfer_iff
#print axioms local_idle_transfer
#print axioms separation
#print axioms tinyWin
end FirstProof.SuccessorClasses
