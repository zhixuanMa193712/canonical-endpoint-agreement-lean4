import Checks
import Weaker
import Corollary
open FirstProof FirstProof.Representatives

namespace Examples
open Checks

-- Replace a child with the next one if the batch starts with a matching pair.
def alternate : Pick (Nat × Bool) Nat := fun _ _ xs x =>
  match xs with
  | _ :: y :: _ => if keyOf demo y = keyOf demo x then y else x
  | _ => x

theorem valid : Valid demo alternate := by
  intro e p xs x h
  unfold alternate
  split
  · split
    next eq => exact ⟨by simp,eq⟩
    next => exact ⟨h,rfl⟩
  · exact ⟨h,rfl⟩

example : trace demo alternate budget root = trace demo first budget root :=
  corollary1 demo lawful alternate valid budget root
example : (trace demo alternate budget root).calls = 14 := by rfl
example : (trace demo alternate ⟨4,8,13⟩ root).stop = .calls := by rfl
example : (trace demo alternate ⟨4,8,13⟩ root).calls = 13 := by rfl
example : (trace demo alternate ⟨0,0,0⟩ (5,false)).stop = .proof 5 := by rfl
example : (trace demo alternate budget (42,false)).stop = .empty := by rfl
example : (trace demo alternate ⟨0,1,1⟩ root).stop = .depth := by rfl
example : (trace demo alternate ⟨4,0,1⟩ root).stop = .expansions := by rfl

inductive State where
  | start | a | b | finish
  deriving DecidableEq, Repr
open State
def k : State → Nat
  | start => 0
  | a | b => 1
  | finish => 2

-- At a the false tactic fails, at b it succeeds idly.
def idle : Model State Bool Nat where
  key := k
  complete x := x == finish
  candidates _ := [false,true]
  step
    | start,false => some a
    | start,true => some b
    | a,false => none
    | b,false => some b
    | _,true => some finish
    | _,false => none

theorem idle_ok : IdleSafe idle := by
  intro x y h t
  cases x <;> cases y <;> cases t <;> first | contradiction | trivial | rfl

example : ¬ Laws idle := by
  intro h
  have bad := h.safe a b rfl false (by simp [idle])
  contradiction

example : Guarantee idle start ⟨2,2,4⟩ ⟨⟨finish,[false,true],[0,1]⟩,2,4⟩ .global := by
  apply (theorem2 idle _ (fun _ _ _ => rfl) idle_ok start ⟨2,2,4⟩
    ⟨⟨finish,[false,true],[0,1]⟩,2,4⟩ rfl).2.2
  intro x y h
  cases x <;> cases y <;> first | contradiction | rfl

-- At position zero a uses false and b uses true.
def positional : Model State Bool Nat :=
  { idle with
    candidates := fun x => match x with
      | a => [false]
      | b => [true]
      | _ => [false,true]
    step := fun x t => match x with
      | start => idle.step start t
      | _ => some finish }

example : positional.candidates a ≠ positional.candidates b := by decide

theorem positional_ok : SoundKey positional positional.key := by
  have rel : Bisim positional (fun x y => k x = k y) := by
    constructor
    · intro x y h
      cases x <;> cases y <;> first | contradiction | rfl
    · intro x y h
      cases x <;> cases y <;> first | contradiction | rfl
    · intro x y h i
      cases x <;> cases y <;> try contradiction
      all_goals
        rcases i with _ | _ | i <;> first | trivial | rfl
  exact fun _ _ h => ⟨_,rel,h⟩

example : Guarantee positional start ⟨2,2,3⟩ ⟨⟨finish,[false,false],[0,0]⟩,2,3⟩ .sibling :=
  (proposition1 positional positional_ok start ⟨2,2,3⟩
    ⟨⟨finish,[false,false],[0,0]⟩,2,3⟩ rfl).2.1
end Examples
