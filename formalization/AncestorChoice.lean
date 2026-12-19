import Ancestor
import Corollary

/-! Corollary 1 with the *same* key for pruning and ancestor tests.
The representative is chosen before the ancestor test. -/
namespace FirstProof.Ancestor
open Representatives
variable {S T K A : Type} (m : Model S T K) (root : S)

def line (x : Node S T) := (before m root x.script).map m.key
def tags (q : Q S T) := q.map (fun x => (mark m x,line m root x))
def ready (q : Q S T) := ∀ x ∈ q, Good m root x

variable [DecidableEq K]

theorem chosen {p : Node S T} {xs : Q S T} {f : Nat}
    (pick : Pick S T) (valid : Valid m pick) (e : Nat)
    (g : Good m root p) (hx : expand m p f = .more xs) :
    ready m root (select m pick e p xs) ∧
    ∀ x ∈ select m pick e p xs, line m root x = line m root p ++ [keyOf m p] := by
  have sub : select m pick e p xs ⊆ xs := by
    intro x mem
    obtain ⟨y,hy,rfl⟩ := List.mem_map.mp mem
    exact (valid e p xs y (Cover.sub m (cover_fresh m [] xs) hy)).1
  constructor
  · have hc := scan_ok m g (Nat.lt_succ_self _) [] (m.candidates p.state) rfl f
    change ScanOK m root _ f _ (expand m p f) at hc
    rw [hx] at hc
    exact fun x h => hc.2 x (sub h)
  · intro x h
    obtain ⟨t,ht⟩ := extends_script m p _ 0 f xs hx x (sub h)
    unfold line
    rw [ht,before_snoc m root _ t p.state (Path.replay_ok m g.1).1,List.map_append]
    rfl

def accepted (ak : S → A) [DecidableEq A] (pick : Pick S T) (e : Nat)
    (p : Node S T) (xs : Q S T) :=
  (select m pick e p xs).filter (passes m ak root p)

theorem accepted_spec {p : Node S T} {xs : Q S T} {f : Nat}
    (pick : Pick S T) (valid : Valid m pick) (e : Nat)
    (g : Good m root p) (hx : expand m p f = .more xs) :
    ready m root (accepted m root m.key pick e p xs) ∧
    tags m root (accepted m root m.key pick e p xs) =
      ((marks m (select m pick e p xs)).filter
        (fun a => decide (a.1 ∉ keyOf m p :: line m root p))).map
        (fun a => (a,line m root p ++ [keyOf m p])) := by
  obtain ⟨rd,eq⟩ := chosen m root pick valid e g hx
  refine ⟨fun x h => rd x (List.mem_filter.mp h).1,?_⟩
  unfold accepted
  generalize select m pick e p xs = ys at *
  clear rd
  induction ys with
  | nil => rfl
  | cons y ys ih =>
    have tail := ih (fun z hz => eq z (List.mem_cons_of_mem _ hz))
    have hd := eq y (by simp)
    simp only [tags,marks,List.map_cons,List.filter_cons] at tail ⊢
    have same : passes m m.key root p y =
        decide ((mark m y).1 ∉ keyOf m p :: line m root p) := by simp [passes,mark,keyOf,line]
    rw [same]
    split <;> simp only [List.map_cons,tail,hd]

omit [DecidableEq K] in
theorem tag_keys {xs ys : Q S T} (eq : tags m root xs = tags m root ys) :
    keys m xs = keys m ys := by
  apply projected
  simpa [tags,marks,Function.comp_def] using congrArg (List.map Prod.fst) eq

namespace Choice
variable (ak : S → A) [DecidableEq A]
def observe (pick : Pick S T) (D : Nat) : Nat → Nat → Q S T → Trace K
  | 0, _, _ => ⟨[],.expansions,0,0⟩
  | _+1, _, [] => ⟨[],.empty,0,0⟩
  | e+1, f, p :: ps =>
    if p.script.length < D then
      match expand m p f with
      | .timeout => ⟨[],.calls,1,f⟩
      | .hit x left => ⟨[keyOf m x],.proof (keyOf m x),1,f-left⟩
      | .more xs =>
        let ys := accepted m root ak pick e p xs
        let n := (m.candidates p.state).length
        (observe pick D e (f-n) (ps ++ ys)).add (keys m ys) n
    else ⟨[],.depth,0,0⟩

def trace (pick : Pick S T) (b : Budget) : Trace K :=
  if m.complete root then ⟨[m.key root],.proof (m.key root),0,0⟩
  else
    let r := observe m root ak pick b.depth b.expansions b.calls [⟨root,[],[]⟩]
    {r with retained := m.key root :: r.retained}

theorem lockstep (law : Laws m) (pick : Pick S T) (valid : Valid m pick)
    (D e f : Nat) (xs ys : Q S T) (eq : tags m root xs = tags m root ys)
    (left : ready m root xs) (right : ready m root ys) :
    observe m root m.key pick D e f xs = observe m root m.key first D e f ys := by
  induction e generalizing f xs ys with
  | zero => simp [observe]
  | succ e ih =>
    cases xs <;> cases ys
    · simp [observe]
    · simp [tags] at eq
    · simp [tags] at eq
    rename_i p ps q qs
    simp only [tags,List.map_cons,List.cons.injEq] at eq
    have same : keyOf m p = keyOf m q := congrArg Prod.fst (congrArg Prod.fst eq.1)
    have depth : p.script.length = q.script.length := congrArg Prod.snd (congrArg Prod.fst eq.1)
    have order := law.ordered _ _ same
    have sh : shape m (expand m p f) = shape m (expand m q f) := by
      unfold expand
      rw [← order]
      exact scan_shape m law p q same depth _ (fun _ h => h) 0 f
    rw [observe,observe,depth]
    split
    · cases hp : expand m p f <;> cases hq : expand m q f <;>
        simp only [hp,hq,shape,Option.some.injEq,Sum.inl.injEq,Sum.inr.injEq,
          Prod.mk.injEq] at sh ⊢ <;> try contradiction
      · rename_i us vs
        have groups := (selected m pick valid e f p us hp).trans
          ((fresh_eq m [] us vs sh).trans (selected m first (first_valid m) e f q vs hq).symm)
        have paths : line m root p = line m root q := congrArg Prod.snd eq.1
        obtain ⟨lu,hu⟩ := accepted_spec m root pick valid e (left p (by simp)) hp
        obtain ⟨rv,hv⟩ := accepted_spec m root first (first_valid m) e (right q (by simp)) hq
        rw [groups,same,paths,← hv] at hu
        have queues : tags m root (ps ++ accepted m root m.key pick e p us) =
            tags m root (qs ++ accepted m root m.key first e q vs) := by
          simp only [tags,List.map_append] at hu ⊢
          rw [eq.2,hu]
        have next := ih (f - (m.candidates q.state).length) _ _ queues
          (fun x hx => (List.mem_append.mp hx).elim
            (fun h => left x (List.mem_cons_of_mem _ h)) (lu x))
          (fun x hx => (List.mem_append.mp hx).elim
            (fun h => right x (List.mem_cons_of_mem _ h)) (rv x))
        rw [order,next,tag_keys m root hu]
      · rw [sh.1,sh.2]
    · rfl

theorem corollary1 (law : Laws m) (pick : Pick S T) (valid : Valid m pick)
    (b : Budget) : trace m root m.key pick b = trace m root m.key first b := by
  unfold trace
  split
  · rfl
  next h =>
    have init : ready m root [⟨root,[],[]⟩] := by
      intro x hx
      simp at hx
      subst x
      exact ⟨.start,Bool.eq_false_iff.mpr h⟩
    rw [lockstep m root law pick valid _ _ _ _ _ rfl init init]

theorem bridge (D e f : Nat) (xs : Q S T) (h : List K) :
    summary (observe m root ak first D e f xs) = (run m ak root true .sibling D e f h xs).map (cost m) := by
  induction e generalizing f xs h with
  | zero => simp [observe,run,summary]
  | succ e ih =>
    cases xs with
    | nil => simp [observe,run,summary]
    | cons p ps =>
      rw [observe,run]
      split
      · cases expand m p f with
        | timeout => rfl
        | hit => rfl
        | more us =>
          have sel : select m first e p us = fresh m [] us := by unfold select; exact List.map_id _
          simp only [accepted,batch,if_true,sel,retain]
          have a := ih (f - (m.candidates p.state).length) (ps ++ (fresh m [] us).filter (passes m ak root p)) (keyOf m p :: h)
          generalize observe m root ak first D e (f - (m.candidates p.state).length)
            (ps ++ (fresh m [] us).filter (passes m ak root p)) = tr at *
          generalize run m ak root true .sibling D e (f - (m.candidates p.state).length)
            (keyOf m p :: h) (ps ++ (fresh m [] us).filter (passes m ak root p)) = out at *
          cases st : tr.stop <;> cases out <;>
            simp [summary,Trace.add,st,cost,Result.charge] at a ⊢ <;> grind
      · rfl

theorem corollary1_search (law : Laws m) (pick : Pick S T) (valid : Valid m pick)
    (b : Budget) :
    summary (trace m root m.key pick b) = (search m m.key root true .sibling b).map (cost m) := by
  rw [corollary1 m root law pick valid b]
  unfold trace search
  split
  · rfl
  · exact bridge m root m.key _ _ _ _ []

#print axioms corollary1
#print axioms corollary1_search
end Choice
end FirstProof.Ancestor
