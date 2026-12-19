import Theorem1
open FirstProof
namespace Checks

-- The flag is ignored by the key. Distinct reachable states with the
-- same key therefore occur both among siblings and across different parents.
def advance : Nat → Nat → Option Nat
  | 0, 0 => some 1
  | 0, 1 => some 1
  | 0, 2 => some 2
  | 1, 3 => some 3
  | 2, 4 => some 3
  | 3, 5 => some 4
  | 4, 6 => some 5
  | 4, 7 => some 5
  | _, _ => none

def offers : Nat → List Nat
  | 0 => [9,0,1,2]
  | 1 => [9,3]
  | 2 => [9,4]
  | 3 => [9,5]
  | 4 => [9,6,7]
  | _ => []

def demo : Model (Nat × Bool) Nat Nat where
  step p t := (advance p.1 t).map (fun n => (n, if t == 1 || t == 4 then true else p.2))
  candidates p := offers p.1
  key := Prod.fst
  complete p := p.1 == 5

theorem lawful : Laws demo where
  completion := by intros s u h; exact congrArg (fun n => n == 5) h
  ordered := by intros s u h; exact congrArg offers h
  safe := by
    intro s u h t _
    change s.1 = u.1 at h
    simp [demo, h, Function.comp_def]

def root := (0, false)
def budget : Budget := ⟨4,8,18⟩
def expected (e c : Nat) : Result (Nat × Bool) Nat :=
  ⟨⟨(5,false),[0,3,5,6],[1,1,1,1]⟩,e,c⟩

-- Exact boundary. The failed tactic 9 costs a call, and the last tactic 7
-- is never tried because 6 closes the proof immediately.
theorem baseline : search demo .full budget root = some (expected 8 18) := by rfl
example : search demo .sibling budget root = some (expected 6 14) := by rfl
example : search demo .global budget root = some (expected 5 12) := by rfl
example : Guarantee demo root budget (expected 8 18) .sibling ∧
    Guarantee demo root budget (expected 8 18) .global :=
  (theorem1_certified demo lawful root budget _ baseline).2

example : search demo .full ⟨4,8,17⟩ root = none := by rfl
example : search demo .full ⟨4,7,18⟩ root = none := by rfl
example : search demo .full ⟨3,8,18⟩ root = none := by rfl
example : search demo .global ⟨4,5,12⟩ root = some (expected 5 12) := by rfl
example : search demo .global ⟨4,5,11⟩ root = none := by rfl
example : search demo .global ⟨4,4,12⟩ root = none := by rfl
example : search demo .global ⟨3,5,12⟩ root = none := by rfl
example : search demo .sibling ⟨4,6,14⟩ root = some (expected 6 14) := by rfl
example : search demo .sibling ⟨4,6,13⟩ root = none := by rfl
example : search demo .full ⟨0,0,0⟩ (5,false) =
    some ⟨⟨(5,false),[],[]⟩,0,0⟩ := by rfl
example : search demo .global ⟨0,0,0⟩ root = none := by rfl
example : search demo .sibling budget (42,false) = none := by rfl

-- Violating safety: one of the two same-key children alone can close.
def unsafeDemo : Model Nat Nat Nat where
  key n := if n == 2 then 1 else n
  complete n := n == 3
  candidates n := if n == 0 then [1,2] else [3]
  step n t := if n == 0 || n == 2 then some t else none

example : ¬ Laws unsafeDemo := by
  intro law
  have bad := law.safe 1 2 rfl 3 (by decide)
  contradiction

example : search unsafeDemo .full ⟨2,3,4⟩ 0 =
    some ⟨⟨3,[2,3],[1,0]⟩,3,4⟩ := by rfl
example : search unsafeDemo .sibling ⟨2,3,4⟩ 0 = none := by rfl
example : search unsafeDemo .global ⟨2,3,4⟩ 0 = none := by rfl

#eval search demo .full budget root
#eval search demo .sibling budget root
#eval search demo .global budget root
end Checks

namespace Checks

example : Finds demo .full root { depth := some 4 } (expected 8 18) :=
  ⟨budget, by simp [Limits.permits,budget], baseline⟩

example : Finds demo .full root { calls := some 18 } (expected 8 18) :=
  ⟨budget, by simp [Limits.permits,budget], baseline⟩

example : Finds demo .full root { expansions := some 8 } (expected 8 18) :=
  ⟨budget, by simp [Limits.permits,budget], baseline⟩

-- Even the same literal candidate can occur twice. Both calls count.
def twice : Model Nat Nat Nat where
  step s t := some (s+t)
  key := id
  complete s := s == 2
  candidates s := if s == 0 then [1,1] else [1]
example : search twice .sibling ⟨2,2,3⟩ 0 =
    some ⟨⟨2,[1,1],[0,0]⟩,2,3⟩ := by rfl
example : search twice .sibling ⟨2,2,2⟩ 0 = none := by rfl

-- The root is already known to global detection. Local detection does not
-- remove a parent cycle. The full and local policies have one extra expansion.
def loopModel : Model Nat Nat Nat where
  step s t := some (s+t)
  key := id
  complete s := s == 2
  candidates s := if s == 0 then [0,1] else [1]
example : search loopModel .full ⟨2,3,5⟩ 0 =
    some ⟨⟨2,[1,1],[1,0]⟩,3,5⟩ := by rfl
example : search loopModel .sibling ⟨2,3,5⟩ 0 =
    some ⟨⟨2,[1,1],[1,0]⟩,3,5⟩ := by rfl
example : search loopModel .global ⟨2,3,5⟩ 0 =
    some ⟨⟨2,[1,1],[1,0]⟩,2,3⟩ := by rfl

-- Safety for every tactic does not suffice when candidate lists differ.
def offerMismatch : Model Nat Nat Nat where
  key n := if n == 2 then 1 else n
  complete n := n == 3
  candidates n := if n == 0 then [1,2] else if n == 2 then [3] else []
  step _ t := some t
example (s u t : Nat) :
    (offerMismatch.step s t).map offerMismatch.key =
    (offerMismatch.step u t).map offerMismatch.key := by rfl
example : ¬ Laws offerMismatch := by
  intro law
  have bad := law.ordered 1 2 rfl
  contradiction
example : search offerMismatch .full ⟨2,3,3⟩ 0 =
    some ⟨⟨3,[2,3],[1,0]⟩,3,3⟩ := by rfl
example : search offerMismatch .global ⟨2,3,3⟩ 0 = none := by rfl
example : search offerMismatch .sibling ⟨2,3,3⟩ 0 = none := by rfl
end Checks
