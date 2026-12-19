import Weaker
import Corollary

/- Section 2.4 and Online Resource 1, Section S8.2. No ancestor checks. -/
namespace FirstProof.RepresentativeExamples
open Weak Representatives
inductive St where
  | root | a | b | c | d | x | y | goal
  deriving Repr, DecidableEq
open St

def key : St → St | b => a | z => z
def obs : St → St | y => x | z => key z

-- false: one-sided idle. true: successor keys split a sibling group.
def model (splitGroup : Bool) : Model St Nat St where
  key := key
  complete z := z == goal
  candidates z := match z with
    | root => [0,1,2]
    | a | b => if splitGroup then [0,1] else [0]
    | _ => [0]
  step z t := match z with
    | root => some (if t == 0 then a else if t == 1 then b else c)
    | c => some d
    | d => some goal
    | a => if splitGroup then some x else none
    | b => if splitGroup then some (if t == 0 then x else y) else some b
    | _ => none

def alt : Pick St Nat := fun _ _ xs z =>
  match xs with
  | _ :: w :: _ => if key w.state = key z.state then w else z
  | _ => z

theorem valid (f : Bool) : Valid (model f) alt := by
  intro e p xs z h
  unfold alt
  split
  · split
    next eq => exact ⟨by simp,eq⟩
    next => exact ⟨h,rfl⟩
  · exact ⟨h,rfl⟩

def runPick (f : Bool) (pick : Pick St Nat) (n : Nat) :=
  trace (model f) pick ⟨4,8,n⟩ root

theorem idleExample :
    (∀ p q, key p = key q → (model false).complete p = (model false).complete q) ∧
    (∀ p q, key p = key q → (model false).candidates p = (model false).candidates q) ∧
    IdleSafe (model false) ∧ Valid (model false) alt ∧
    (runPick false first 6).stop = .proof goal ∧ (runPick false alt 6).stop = .calls ∧
    (runPick false first 7).calls = 6 ∧ (runPick false alt 7).calls = 7 ∧
    (runPick false alt 7).stop = .proof goal := by
  refine ⟨?_,?_,?_,valid _,rfl,rfl,rfl,rfl,rfl⟩
  · intro p q e; cases p <;> cases q <;> first | contradiction | rfl
  · intro p q e; cases p <;> cases q <;> first | contradiction | rfl
  · intro p q e t
    cases p <;> cases q <;> first | contradiction | rfl | trivial

def R (p q : St) := obs p = obs q

theorem bisim : Bisim (model true) R := by
  constructor
  · intro p q e; cases p <;> cases q <;> first | contradiction | rfl
  · intro p q e; cases p <;> cases q <;> first | contradiction | rfl
  · intro p q e i
    by_cases he : p = q
    · subst q
      cases atPos (model true) p i <;> simp [MatchStep,R]
    · cases p <;> cases q <;> try contradiction
      all_goals
        match i with
        | 0 | 1 | _+2 => first | exact Eq.refl _ | trivial

theorem behaviorExample :
    SoundKey (model true) (model true).key ∧ Valid (model true) alt ∧
    (runPick true first 8).stop = .proof goal ∧ (runPick true alt 8).stop = .calls ∧
    (runPick true first 9).calls = 8 ∧ (runPick true alt 9).calls = 9 ∧
    (runPick true alt 9).stop = .proof goal := by
  refine ⟨?_,valid _,rfl,rfl,rfl,rfl,rfl⟩
  intro p q e
  refine ⟨R,bisim,?_⟩
  cases p <;> cases q <;> first | contradiction | rfl

-- The two weakenings are incomparable, even with identical candidate lists.
theorem idleNotPositional : ¬ SoundKey (model false) (model false).key := by
  intro sound
  obtain ⟨R',law,ab⟩ := sound a b rfl
  have h : False := law.step a b ab 0
  exact h

theorem positionalNotIdle : ¬ IdleSafe (model true) := by
  intro idle
  have h : x = y := idle a b rfl 1
  contradiction

#print axioms idleNotPositional
#print axioms positionalNotIdle
#print axioms idleExample
#print axioms behaviorExample
#eval runPick false first 7
#eval runPick false alt 7
#eval runPick true first 9
#eval runPick true alt 9
end FirstProof.RepresentativeExamples
