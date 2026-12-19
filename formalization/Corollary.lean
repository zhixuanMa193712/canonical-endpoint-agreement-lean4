import Theorem1

/-! Appendix A.3. Trace of retained groups, including failed searches.
The selection function may depend on the remaining expansion budget, parent,
whole batch and first child. Any sequence of random choices can be fixed in
advance using the expansion index. -/
namespace FirstProof
namespace Representatives
variable {S T K : Type} (m : Model S T K)
abbrev Pick (S T : Type) := Nat → Node S T → Q S T → Node S T → Node S T

def first : Pick S T := fun _ _ _ x => x

def Valid (pick : Pick S T) := ∀ e p xs x, x ∈ xs →
  pick e p xs x ∈ xs ∧ keyOf m (pick e p xs x) = keyOf m x

theorem first_valid : Valid m first := fun _ _ _ _ h => ⟨h,rfl⟩

def mark (p : Node S T) := (keyOf m p,p.script.length)
def marks (xs : Q S T) := xs.map (mark m)

def shape : Scan S T → Option (Sum (K × Nat) (List (K × Nat)))
  | .timeout => none
  | .hit x left => some (.inl (keyOf m x,left))
  | .more xs => some (.inr (marks m xs))

theorem scan_shape (law : Laws m) (p q : Node S T)
    (eq : keyOf m p = keyOf m q) (depth : p.script.length = q.script.length)
    (ts : List T) (sub : ∀ t ∈ ts, t ∈ m.candidates p.state) (i f : Nat) :
    shape m (scan m p i f ts) = shape m (scan m q i f ts) := by
  induction ts generalizing i f with
  | nil => simp [scan]
  | cons t ts ih =>
    have agree := law.safe _ _ eq t (sub t (by simp))
    cases f with
    | zero => simp [scan]
    | succ f =>
      have tail := ih (fun u hu => sub u (by simp [hu])) (i+1) f
      cases ep : m.step p.state t <;> cases eq' : m.step q.state t <;>
        simp [ep,eq'] at agree
      · simpa only [scan,ep,eq'] using tail
      · rename_i a b
        have hc := law.completion _ _ agree
        simp only [scan,ep,eq',← hc]
        split
        · simp [shape,Node.child,keyOf,agree]
        · cases hp : scan m p (i+1) f ts <;> cases hq : scan m q (i+1) f ts <;>
            simp [hp,hq,shape,Scan.push,marks,mark,keyOf,Node.child,agree,depth] at tail ⊢ <;>
            exact tail

theorem siblings (p : Node S T) (ts : List T) (i f : Nat) (xs : Q S T)
    (h : scan m p i f ts = .more xs) :
    ∀ x ∈ xs, x.script.length = p.script.length + 1 := by
  induction ts generalizing i f xs with
  | nil => simp [scan] at h; subst xs; simp
  | cons t ts ih =>
    cases f with
    | zero => simp [scan] at h
    | succ f =>
      rw [scan] at h
      cases e : m.step p.state t with
      | none => rw [e] at h; exact ih _ _ xs h
      | some u =>
        rw [e] at h
        dsimp only at h
        split at h
        · contradiction
        · cases r : scan m p (i+1) f ts <;> simp [r,Scan.push] at h
          rw [← h]
          simp [Node.child]; exact ih _ _ _ r

variable [DecidableEq K]
def select (pick : Pick S T) (e : Nat) (p : Node S T) (xs : Q S T) :=
  (fresh m [] xs).map (pick e p xs)

theorem selected (pick : Pick S T) (valid : Valid m pick) (e f : Nat)
    (p : Node S T) (xs : Q S T) (hx : expand m p f = .more xs) :
    marks m (select m pick e p xs) = marks m (fresh m [] xs) := by
  unfold marks select
  rw [List.map_map]
  apply List.map_congr_left
  intro x hx'
  have mem := Cover.sub m (cover_fresh m [] xs) hx'
  obtain ⟨hm,hk⟩ := valid e p xs x mem
  have d := siblings m p _ 0 f xs hx
  simp only [Function.comp_apply,mark,hk,d _ hm,d _ mem]

theorem fresh_eq (seen : List K) (xs ys : Q S T) (h : marks m xs = marks m ys) :
    marks m (fresh m seen xs) = marks m (fresh m seen ys) := by
  induction xs generalizing seen ys with
  | nil => simp [marks] at h; simp [h]
  | cons x xs ih =>
    cases ys with
    | nil => simp [marks] at h
    | cons y ys =>
      simp only [marks,List.map_cons,List.cons.injEq] at h
      have he := congrArg Prod.fst h.1
      change keyOf m x = keyOf m y at he
      rw [fresh,fresh,he]
      split
      · exact ih _ _ h.2
      · exact List.cons.injEq .. |>.mpr ⟨h.1,ih _ _ h.2⟩

inductive Stop where
  | proof (key : K)
  | calls | expansions | depth | empty
  deriving Repr, DecidableEq

structure Trace (K : Type) where
  retained : List K
  stop : Stop (K := K)
  expansions : Nat
  calls : Nat
  deriving Repr, DecidableEq

def Trace.add (r : Trace K) (ks : List K) (n : Nat) : Trace K :=
  ⟨ks ++ r.retained,r.stop,r.expansions+1,r.calls+n⟩

-- Only complete nonwinning batches are committed to the queue. A hit
-- records the terminal key. A timeout consumes all remaining calls.
def observe (pick : Pick S T) (D : Nat) : Nat → Nat → Q S T → Trace K
  | 0, _, _ => ⟨[],.expansions,0,0⟩
  | _+1, _, [] => ⟨[],.empty,0,0⟩
  | e+1, f, p :: ps =>
    if p.script.length < D then
      match expand m p f with
      | .timeout => ⟨[],.calls,1,f⟩
      | .hit x left => ⟨[keyOf m x],.proof (keyOf m x),1,f-left⟩
      | .more xs =>
        let ys := select m pick e p xs
        let n := (m.candidates p.state).length
        (observe pick D e (f-n) (ps ++ ys)).add (keys m ys) n
    else ⟨[],.depth,0,0⟩

def trace (pick : Pick S T) (b : Budget) (s : S) : Trace K :=
  if m.complete s then ⟨[m.key s],.proof (m.key s),0,0⟩
  else
    let r := observe m pick b.depth b.expansions b.calls [⟨s,[],[]⟩]
    {r with retained := m.key s :: r.retained}

omit [DecidableEq K] in
theorem projected {xs ys : Q S T} (h : marks m xs = marks m ys) :
    keys m xs = keys m ys := by
  simpa [marks,mark,keys,Function.comp_def] using congrArg (List.map Prod.fst) h

theorem lockstep (law : Laws m) (pick : Pick S T) (valid : Valid m pick)
    (D e f : Nat) (xs ys : Q S T) (eq : marks m xs = marks m ys) :
    observe m pick D e f xs = observe m first D e f ys := by
  induction e generalizing f xs ys with
  | zero => simp [observe]
  | succ e ih =>
    cases xs <;> cases ys
    · simp [observe]
    · simp [marks] at eq
    · simp [marks] at eq
    rename_i p ps q qs
    simp only [marks,List.map_cons,List.cons.injEq] at eq
    have same : keyOf m p = keyOf m q := congrArg Prod.fst eq.1
    have depth : p.script.length = q.script.length := congrArg Prod.snd eq.1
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
        have queues : marks m (ps ++ select m pick e p us) =
            marks m (qs ++ select m first e q vs) := by
          simp only [marks,List.map_append] at groups ⊢
          rw [eq.2,groups]
        rw [order,ih _ _ _ queues,projected m groups]
      · rw [sh.1,sh.2]
    · rfl

theorem corollary1 (law : Laws m) (pick : Pick S T) (valid : Valid m pick)
    (b : Budget) (s : S) : trace m pick b s = trace m first b s := by
  unfold trace
  split
  · rfl
  · rw [lockstep m law pick valid _ _ _ _ _ rfl]

-- Connect the trace semantics to the exact search of Theorem 1.
def summary (r : Trace K) : Option (K × Nat × Nat) :=
  match r.stop with
  | .proof k => some (k,r.expansions,r.calls)
  | _ => none

def cost (r : Result S T) := (keyOf m r.last,r.expansions,r.calls)

theorem bridge (D e f : Nat) (xs : Q S T) (h : List K) :
    summary (observe m first D e f xs) = (run m .sibling D e f h xs).map (cost m) := by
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
          simp only [sel,retain]
          have a := ih (f - (m.candidates p.state).length) (ps ++ fresh m [] us) (keyOf m p :: h)
          generalize observe m first D e (f - (m.candidates p.state).length)
            (ps ++ fresh m [] us) = tr at *
          generalize run m .sibling D e (f - (m.candidates p.state).length)
            (keyOf m p :: h) (ps ++ fresh m [] us) = out at *
          cases st : tr.stop <;> cases out <;>
            simp [summary,Trace.add,st,cost,Result.charge] at a ⊢ <;> grind
      · rfl

theorem corollary1_search (law : Laws m) (pick : Pick S T) (valid : Valid m pick)
    (b : Budget) (s : S) :
    summary (trace m pick b s) = (search m .sibling b s).map (cost m) := by
  rw [corollary1 m law pick valid b s]
  unfold trace search
  split
  · rfl
  · exact bridge m _ _ _ _ []

#print axioms corollary1
#print axioms corollary1_search
end Representatives
end FirstProof
