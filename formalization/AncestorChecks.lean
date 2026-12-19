import AncestorChoice
import ExtraChecks

namespace FirstProof.Ancestor.Tests
open Representatives

-- A two-edge return to the root. It must not be mistaken for a self-loop.
def cycle : Model Nat Nat Nat where
  key := id
  complete x := x == 3
  candidates x := if x == 1 then [0,2] else [x+1]
  step _ t := some t

theorem cycle_law : Laws cycle := by
  constructor <;> intro x y h <;> change x = y at h <;> subst y <;> intros <;> rfl

def tight : Budget := ⟨3,3,4⟩
def path : Result Nat Nat := ⟨⟨3,[1,2,3],[0,1,0]⟩,3,4⟩

example : FirstProof.search cycle .full tight 0 = none := by rfl
example : search cycle id 0 true .full tight = some path := by rfl
example : search cycle id 0 true .sibling tight = some path := by rfl
example : search cycle id 0 true .global tight = some path := by rfl
example : search cycle id 0 true .sibling ⟨3,3,3⟩ = none := by rfl
example : search cycle id 0 true .sibling ⟨2,3,4⟩ = none := by rfl
example : search cycle id 0 true .sibling ⟨3,2,4⟩ = none := by rfl
example : search cycle id 3 true .full ⟨0,0,0⟩ = some ⟨⟨3,[],[]⟩,0,0⟩ := by rfl
example : Guarantee cycle id 0 tight path .sibling ∧ Guarantee cycle id 0 tight path .global :=
  same_key cycle 0 cycle_law tight path rfl

-- A strict refinement can invalidate representative invariance.
-- root -> a,b,c. The first two share a key. Both point to a.
-- c -> d -> goal. Expanding the extra a costs the last call.
inductive St where
  | root | a | b | c | d | goal
  deriving Repr, DecidableEq
open St

def key : St → Nat
  | root => 0
  | a | b => 1
  | c => 2
  | d => 3
  | goal => 4

def exampleModel : Model St Nat Nat where
  key := key
  complete s := s == goal
  candidates s := if s == root then [0,1,2] else [0]
  step s t := some (match s with
    | root => if t == 0 then a else if t == 1 then b else c
    | a | b => a
    | c => d
    | d | goal => goal)

theorem lawful : Laws exampleModel := by
  constructor <;> intro x y h <;> cases x <;> cases y <;>
    first | contradiction | (intros; rfl)

def other : Pick St Nat := fun _ _ xs x =>
  match xs with
  | _ :: y :: _ => if key y.state = key x.state then y else x
  | _ => x

theorem valid : Valid exampleModel other := by
  intro e p xs x h
  unfold other
  split
  · split
    next eq => exact ⟨by simp,eq⟩
    next => exact ⟨h,rfl⟩
  · exact ⟨h,rfl⟩

def limit : Budget := ⟨4,8,6⟩
def larger : Budget := ⟨4,8,7⟩
def outcome (pick : Pick St Nat) (budget : Budget) :=
  Choice.trace exampleModel root id pick budget

-- Same key for grouping and ancestor rejection: identical traces.
example : Choice.trace exampleModel root key other limit =
    Choice.trace exampleModel root key first limit :=
  Choice.corollary1 exampleModel root lawful other valid limit

-- Fine key = state identity, coarse key = key. All tactics agree on
-- coarse duplicates, even outside their candidate lists.
theorem finer_counterexample :
    Laws exampleModel ∧
    (∀ x y, key x = key y → ∀ t,
      (exampleModel.step x t).map key = (exampleModel.step y t).map key) ∧
    Refines exampleModel id ∧ key a = key b ∧ id a ≠ id b ∧
    Valid exampleModel other ∧
    (outcome first limit).stop = .proof 4 ∧
    (outcome other limit).stop = .calls ∧
    (outcome first larger).calls = 6 ∧ (outcome other larger).calls = 7 ∧
    (outcome other larger).stop = .proof 4 := by
  refine ⟨lawful,?_,fun x y e => congrArg key e,rfl,by decide,valid,rfl,rfl,rfl,rfl,rfl⟩
  intro x y h t
  cases x <;> cases y <;> first | contradiction | rfl

-- Same branch, different representative. The first policy deletes a self-loop.
example : (outcome first limit).retained = [0,1,2,3,4] := by rfl
example : (outcome other limit).retained = [0,1,2,1,3] := by rfl

-- Distinct siblings with the same coarse key, only the first matches
-- an ancestor. Checking first would keep b. Exp71 chooses first, then rejects.
def pa : Node St Nat := ⟨a,[],[]⟩
def siblings : Q St Nat := [pa.child 0 0 a,pa.child 1 1 b]
example : batch exampleModel id a true .sibling pa [1] siblings = [] := by rfl
example : retain exampleModel .sibling [1] (siblings.filter (passes exampleModel id a pa)) =
    [pa.child 1 1 b] := by rfl

#print axioms finer_counterexample
end FirstProof.Ancestor.Tests
