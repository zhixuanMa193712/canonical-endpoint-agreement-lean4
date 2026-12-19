import Std

/-!
Theorem 1. Deterministic breadth-first proof search with first-occurrence pruning.
Lean 4.27.0. The only dependency is Std. All budgets are natural numbers.
A successful run returns the exact path (including zero-based candidate positions),
the final state, and the two actual resource counts.
-/
namespace FirstProof
variable {S T K : Type}

structure Model (S T K : Type) where
  step : S → T → Option S
  candidates : S → List T
  key : S → K
  complete : S → Bool

/-- The three mathematical hypotheses. Safety is needed only for listed tactics. -/
structure Laws (m : Model S T K) : Prop where
  completion : ∀ s u, m.key s = m.key u → m.complete s = m.complete u
  ordered : ∀ s u, m.key s = m.key u → m.candidates s = m.candidates u
  safe : ∀ s u, m.key s = m.key u → ∀ t ∈ m.candidates s,
    (m.step s t).map m.key = (m.step u t).map m.key

structure Node (S T : Type) where
  state : S
  script : List T
  positions : List Nat
  deriving Repr

def Node.child (p : Node S T) (i : Nat) (t : T) (s : S) : Node S T :=
  ⟨s, p.script ++ [t], p.positions ++ [i]⟩

abbrev Q (S T : Type) := List (Node S T)

inductive Scan (S T : Type) where
  | timeout
  | more (children : Q S T)
  | hit (child : Node S T) (left : Nat)
  deriving Repr

-- Earlier incomplete children matter only when the whole list finishes without a hit.
def Scan.push (x : Node S T) : Scan S T → Scan S T
  | .more xs => .more (x :: xs)
  | r => r

variable (m : Model S T K)
def keyOf (p : Node S T) : K := m.key p.state
def keys (q : Q S T) := q.map (keyOf m)

def scan (p : Node S T) (i fuel : Nat) (ts : List T) : Scan S T :=
  match ts, fuel with
  | [], _ => .more []
  | _ :: _, 0 => .timeout
  | t :: rest, f+1 =>
    match m.step p.state t with
    | none => scan p (i+1) f rest
    | some s =>
      let x := p.child i t s
      if m.complete s then .hit x f
      else Scan.push x (scan p (i+1) f rest)

def expand (p : Node S T) (fuel : Nat) :=
  scan m p 0 fuel (m.candidates p.state)

-- A larger call budget preserves any completed scan, including a partial last list.
theorem scan_more_extra (p : Node S T) (ts : List T) (i f d : Nat) (xs : Q S T)
    (h : scan m p i f ts = .more xs) :
    scan m p i (f+d) ts = .more xs ∧ ts.length ≤ f := by
  induction ts generalizing i f xs with
  | nil => simp [scan] at h ⊢; exact h
  | cons t ts ih =>
    cases f with
    | zero => simp [scan] at h
    | succ f =>
      simp only [Nat.succ_add, scan] at h ⊢
      cases e : m.step p.state t with
      | none =>
        simp only [e] at h ⊢
        obtain ⟨a,b⟩ := ih _ _ _ h
        exact ⟨a, Nat.succ_le_succ b⟩
      | some s =>
        simp only [e] at h ⊢
        split at h
        · contradiction
        next hc =>
          rw [if_neg hc]
          cases hx : scan m p (i+1) f ts <;> simp [hx, Scan.push] at h
          obtain ⟨a,b⟩ := ih _ _ _ hx
          exact ⟨by rw [a]; simp [Scan.push,h], Nat.succ_le_succ b⟩

theorem scan_hit_extra (p : Node S T) (ts : List T) (i f d : Nat)
    (x : Node S T) (r : Nat) (h : scan m p i f ts = .hit x r) :
    scan m p i (f+d) ts = .hit x (r+d) ∧ r < f := by
  induction ts generalizing i f with
  | nil => simp [scan] at h
  | cons t ts ih =>
    cases f with
    | zero => simp [scan] at h
    | succ f =>
      simp only [Nat.succ_add, scan] at h ⊢
      cases e : m.step p.state t with
      | none =>
        simp only [e] at h ⊢
        obtain ⟨a,b⟩ := ih _ _ h
        exact ⟨a, by omega⟩
      | some s =>
        simp only [e] at h ⊢
        split at h
        next hc =>
          simp only [Scan.hit.injEq] at h
          rw [if_pos hc, h.1, h.2]
          simp
        next hc =>
          rw [if_neg hc]
          cases hx : scan m p (i+1) f ts <;> simp [hx, Scan.push] at h
          obtain ⟨a,b⟩ := ih _ _ (hx.trans (by rw [h.1,h.2]))
          exact ⟨by rw [a]; rfl, by omega⟩


-- A completed, unsuccessful expansion transfers to another representative.
-- Only the child keys, not the child states or the paths, are transported.
theorem scan_transport (law : Laws m) (p q : Node S T)
    (eq : keyOf m p = keyOf m q) (ts : List T)
    (sub : ∀ t ∈ ts, t ∈ m.candidates p.state)
    (i f : Nat) (xs : Q S T) (h : scan m p i f ts = .more xs) :
    ∃ ys, scan m q i f ts = .more ys ∧ keys m ys = keys m xs := by
  induction ts generalizing i f xs with
  | nil =>
    simp [scan] at h
    exact ⟨[], by simp [scan], by rw [← h]⟩
  | cons t ts ih =>
    have agree := law.safe _ _ eq t (sub t (by simp))
    have sub' : ∀ u ∈ ts, u ∈ m.candidates p.state :=
      fun u hu => sub u (by simp [hu])
    cases f with
    | zero => simp [scan] at h
    | succ f =>
      cases ep : m.step p.state t <;> cases eq' : m.step q.state t <;>
        simp [ep,eq'] at agree
      · simp only [scan, ep,eq'] at h ⊢
        exact ih sub' _ _ _ h
      · rename_i a b
        have hc := law.completion _ _ agree
        simp only [scan, ep, eq', ← hc] at h ⊢
        split at h
        · contradiction
        next hn =>
          cases hx : scan m p (i+1) f ts <;> simp [hx, Scan.push] at h
          obtain ⟨ys,hy,hk⟩ := ih sub' _ _ _ hx
          refine ⟨q.child i t b :: ys, by rw [if_neg hn, hy]; rfl, ?_⟩
          rw [← h]
          simp only [keys, List.map_cons, keyOf, Node.child] at hk ⊢
          rw [hk, agree]

inductive Policy where
  | full | sibling | global
  deriving Repr, DecidableEq

variable [DecidableEq K]

def fresh (seen : List K) : Q S T → Q S T
  | [] => []
  | x :: xs =>
    if keyOf m x ∈ seen then fresh seen xs
    else x :: fresh (keyOf m x :: seen) xs

-- hist contains expanded keys. The queue contains all other retained nodes.
def retain (mode : Policy) (seen : List K) (xs : Q S T) :=
  match mode with
  | .full => xs
  | .sibling => fresh m [] xs
  | .global => fresh m seen xs

structure Result (S T : Type) where
  last : Node S T
  expansions : Nat
  calls : Nat
  deriving Repr

def Result.charge (r : Result S T) (n : Nat) : Result S T :=
  ⟨r.last, r.expansions+1, r.calls+n⟩

-- Depth D permits creating nodes at D, but not expanding them.
-- If the queue head is at the depth limit, later nodes cannot be shallower.
def run (mode : Policy) (depth : Nat) : Nat → Nat → List K → Q S T → Option (Result S T)
  | 0, _, _, _ => none
  | _+1, _, _, [] => none
  | e+1, f, hist, p :: ps =>
    if p.script.length < depth then
      match expand m p f with
      | .timeout => none
      | .hit x left => some ⟨x, 1, f-left⟩
      | .more xs =>
        let h := keyOf m p :: hist
        let ys := retain m mode (h ++ keys m ps) xs
        let n := (m.candidates p.state).length
        (run mode depth e (f-n) h (ps ++ ys)).map (fun r => r.charge n)
    else none

structure Budget where
  depth : Nat
  expansions : Nat
  calls : Nat
  deriving Repr

def search (mode : Policy) (b : Budget) (s : S) : Option (Result S T) :=
  let root : Node S T := ⟨s, [], []⟩
  if m.complete s then some ⟨root, 0, 0⟩
  else run m mode b.depth b.expansions b.calls [] [root]

-- The right queue is the full queue. A skipped entry must already have a
-- representative in the expanded history or earlier in the left queue.
inductive Cover : List K → Q S T → Q S T → Prop where
  | nil {h} : Cover h [] []
  | skip {h x ys xs} : keyOf m x ∈ h → Cover h ys xs → Cover h ys (x :: xs)
  | keep {h x ys xs} : Cover (keyOf m x :: h) ys xs →
      Cover h (x :: ys) (x :: xs)

-- All previously expanded keys are represented by completed nonwinning scans.
-- Every key produced by such a scan remains known (expanded or still queued).
def Closed (h : List K) (q : Q S T) : Prop :=
  ∀ p : Node S T, keyOf m p ∈ h →
    ∃ f xs, expand m p f = .more xs ∧
      ∀ k ∈ keys m xs, k ∈ h ++ keys m q


omit [DecidableEq K] in
theorem Cover.weaken {h h' : List K} {ys xs : Q S T}
    (c : Cover m h ys xs) (inc : h ⊆ h') : Cover m h' ys xs := by
  induction c generalizing h' with
  | nil => exact .nil
  | skip hx _ ih => exact .skip (inc hx) (ih inc)
  | keep _ ih =>
    apply Cover.keep
    apply ih
    intro a ha
    simp only [List.mem_cons] at ha ⊢
    exact ha.imp_right (fun h => inc h)

omit [DecidableEq K] in
theorem Cover.append {h : List K} {ys xs zs ws : Q S T}
    (c : Cover m h ys xs) (b : Cover m (h ++ keys m ys) zs ws) :
    Cover m h (ys ++ zs) (xs ++ ws) := by
  induction c with
  | nil => simpa [keys] using b
  | skip hx _ ih => exact .skip hx (ih b)
  | keep _ ih =>
    apply Cover.keep
    apply ih
    apply Cover.weaken m b
    intro k hk
    simp only [keys, List.map_cons, List.mem_append, List.mem_cons] at hk ⊢
    grind only

omit [DecidableEq K] in
theorem cover_self (h : List K) (xs : Q S T) : Cover m h xs xs := by
  induction xs generalizing h with
  | nil => exact .nil
  | cons x xs ih => exact .keep (ih _)

theorem cover_fresh (h : List K) (xs : Q S T) :
    Cover m h (fresh m h xs) xs := by
  induction xs generalizing h with
  | nil => exact .nil
  | cons x xs ih =>
    rw [fresh]
    split
    next hx => exact .skip hx (ih _)
    next => exact .keep (ih _)

theorem cover_retain (mode : Policy) (h : List K) (xs : Q S T) :
    Cover m h (retain m mode h xs) xs := by
  cases mode with
  | full => exact cover_self m h xs
  | sibling => exact Cover.weaken m (cover_fresh m [] xs) (by simp)
  | global => exact cover_fresh m h xs

omit [DecidableEq K] in
theorem Cover.known {h : List K} {ys xs : Q S T}
    (c : Cover m h ys xs) : keys m xs ⊆ h ++ keys m ys := by
  induction c with
  | nil => simp [keys]
  | skip hx _ ih =>
    intro k hk
    simp only [keys,List.map_cons,List.mem_cons] at hk
    rcases hk with rfl | hk
    · exact List.mem_append_left _ hx
    · exact ih hk
  | keep _ ih =>
    intro k hk
    simp only [keys,List.map_cons,List.mem_append,List.mem_cons] at hk ⊢
    rcases hk with rfl | hk
    · exact .inr (.inl rfl)
    · have h := ih hk
      simp only [keys,List.mem_append,List.mem_cons] at h
      grind only

omit [DecidableEq K] in
theorem Cover.skipSuffix {h : List K} {ys xs : Q S T}
    (c : Cover m h ys xs) (zs : Q S T) (all : keys m zs ⊆ h ++ keys m ys) :
    Cover m h ys (xs ++ zs) := by
  have aux (seen : List K) (us : Q S T) (sub : keys m us ⊆ seen) :
      Cover m seen [] us := by
    induction us with
    | nil => exact .nil
    | cons u us ih =>
      exact .skip (sub (by simp [keys])) (ih (fun _ ha => sub (List.mem_cons_of_mem _ ha)))
  simpa using Cover.append m c (aux _ _ all)

theorem closed_next (law : Laws m) {h : List K} {p : Node S T} {ps : Q S T}
    (inv : Closed m h (p :: ps)) (mode : Policy) {f : Nat} {xs : Q S T}
    (hx : expand m p f = .more xs) :
    Closed m (keyOf m p :: h)
      (ps ++ retain m mode ((keyOf m p :: h) ++ keys m ps) xs) := by
  intro q hq
  rcases List.mem_cons.mp hq with hqp | hq
  · obtain ⟨ys,hy,hk⟩ := scan_transport m law p q hqp.symm
      (m.candidates p.state) (fun _ ht => ht) 0 f xs hx
    refine ⟨f, ys, ?_, ?_⟩
    · unfold expand
      rw [law.ordered _ _ hqp]
      exact hy
    · intro k ha
      rw [hk] at ha
      have hb := Cover.known m (cover_retain m mode
        ((keyOf m p :: h) ++ keys m ps) xs) ha
      simpa only [keys,List.map_append,List.append_assoc] using hb
  · obtain ⟨g,ys,hy,hk⟩ := inv q hq
    refine ⟨g,ys,hy,?_⟩
    intro k ha
    have hb := hk k ha
    simp only [keys,List.map_cons,List.map_append,List.mem_append,List.mem_cons] at hb ⊢
    grind only


/- If the full run expands a node whose key is in the pruned history,
its scan cannot be the first success, and it adds no unknown key. -/
omit [DecidableEq K] in
theorem replay_history {h : List K} {q : Q S T} {p : Node S T}
    (inv : Closed m h q) (seen : keyOf m p ∈ h) (f : Nat) :
    ∃ xs, expand m p f = .timeout ∨
      (expand m p f = .more xs ∧ keys m xs ⊆ h ++ keys m q) := by
  obtain ⟨g,ys,hy,sub⟩ := inv p seen
  have a := (scan_more_extra m p _ 0 g f ys hy).1
  rw [Nat.add_comm] at a
  cases e : expand m p f with
  | timeout => exact ⟨[], .inl rfl⟩
  | more xs =>
    have b := (scan_more_extra m p _ 0 f g xs e).1
    have hxy := Scan.more.inj (b.symm.trans a)
    subst xs
    exact ⟨ys, .inr ⟨rfl, fun {_} hk => sub _ hk⟩⟩
  | hit x r =>
    have b := (scan_hit_extra m p _ 0 f g x r e).1
    rw [a] at b
    contradiction

/-- Same node (state, tactic script and positions), with no larger costs. -/
def Preserves (a b : Result S T) : Prop :=
  a.last = b.last ∧ a.expansions ≤ b.expansions ∧ a.calls ≤ b.calls

/-- Simulation for arbitrary intermediate queues. Budgets may be larger on
the pruned side, since skipped full expansions do not consume its resources. -/
theorem simulate (law : Laws m) (mode : Policy) (D e : Nat)
    {E f F : Nat} {oldHist h : List K} {ys xs : Q S T} {r : Result S T}
    (eLe : e ≤ E) (fLe : f ≤ F) (cov : Cover m h ys xs) (inv : Closed m h ys)
    (win : run m .full D e f oldHist xs = some r) :
    ∃ r', run m mode D E F h ys = some r' ∧ Preserves r' r := by
  induction e generalizing E f F oldHist h ys xs r with
  | zero => simp [run] at win
  | succ e ih =>
    cases xs with
    | nil => simp [run] at win
    | cons p ps =>
      rw [run] at win
      split at win
      next depthOK =>
        cases cov with
        | skip seen tail =>
          obtain ⟨zs, hz | ⟨hz,sub⟩⟩ := replay_history m inv seen f
          · simp [hz] at win
          · simp only [hz,retain,Option.map_eq_some_iff] at win
            obtain ⟨a,ha,rfl⟩ := win
            obtain ⟨b,hb,hba⟩ := ih (by omega : e ≤ E)
              (Nat.le_trans (Nat.sub_le _ _) fLe)
              (Cover.skipSuffix m tail zs sub) inv ha
            refine ⟨b,hb,?_⟩
            unfold Preserves Result.charge at *
            simp only at *
            exact ⟨hba.1, by omega, by omega⟩
        | keep tail =>
          obtain ⟨d,rfl⟩ := Nat.exists_eq_add_of_le fLe
          cases E with
          | zero => omega
          | succ E =>
            rw [run, if_pos depthOK]
            cases hx : expand m p f with
            | timeout => simp [hx] at win
            | hit x left =>
              obtain ⟨hx',hlt⟩ := scan_hit_extra m p _ 0 f d x left hx
              have y : expand m p (f+d) = .hit x (left+d) := hx'
              simp only [hx,Option.some.injEq] at win
              subst r
              rw [y]
              exact ⟨_,rfl,rfl,Nat.le_refl _,by simp; omega⟩
            | more zs =>
              obtain ⟨hx',cost⟩ := scan_more_extra m p _ 0 f d zs hx
              have y : expand m p (f+d) = .more zs := hx'
              simp only [hx,retain,Option.map_eq_some_iff] at win
              obtain ⟨a,ha,rfl⟩ := win
              have nxt := closed_next m law inv mode hx
              have cv := Cover.append m tail (cover_retain m mode _ zs)
              obtain ⟨b,hb,hba⟩ := ih (Nat.le_of_succ_le_succ eLe)
                (Nat.sub_le_sub_right (Nat.le_add_right f d) _) cv nxt ha
              rw [y]
              simp only [hb,Option.map_some]
              exact ⟨_,rfl,hba.1,Nat.succ_le_succ hba.2.1,
                Nat.add_le_add_right hba.2.2 _⟩
      next => simp at win


/-- Specialize the simulation to the initial queues. -/
theorem initial (law : Laws m) (mode : Policy) (b : Budget) (s : S)
    {r : Result S T} (win : search m .full b s = some r) :
    ∃ a, search m mode b s = some a ∧ Preserves a r := by
  unfold search at win ⊢
  dsimp only at win ⊢
  split at win
  next h =>
    rw [if_pos h]
    exact ⟨r,win,rfl,Nat.le_refl _,Nat.le_refl _⟩
  next h =>
    rw [if_neg h]
    exact simulate m law mode _ _ (Nat.le_refl _) (Nat.le_refl _)
      (cover_self m [] _) (by intro p hp; simp at hp) win

/-- Theorem 1, with equality of the entire final node (not just its key). -/
theorem theorem1 (law : Laws m) (b : Budget) (s : S) (r : Result S T)
    (win : search m .full b s = some r) :
    ∃ localRun globalRun,
      search m .sibling b s = some localRun ∧
      search m .global b s = some globalRun ∧
      localRun.last = r.last ∧ globalRun.last = r.last ∧
      localRun.expansions ≤ r.expansions ∧ globalRun.expansions ≤ r.expansions ∧
      localRun.calls ≤ r.calls ∧ globalRun.calls ≤ r.calls := by
  obtain ⟨a,ha,ea,na,ca⟩ := initial m law .sibling b s win
  obtain ⟨g,hg,eg,ng,cg⟩ := initial m law .global b s win
  exact ⟨a,g,ha,hg,ea,eg,na,ng,ca,cg⟩

-- Independent check of what a successful run means, without assuming Laws.
inductive Path (root : S) : Node S T → Prop where
  | start : Path root ⟨root, [], []⟩
  | extend {p : Node S T} {t : T} {u : S} (pre post : List T) :
      Path root p → m.complete p.state = false →
      m.candidates p.state = pre ++ (t :: post) → m.step p.state t = some u →
      Path root (p.child pre.length t u)

def Good (s : S) (p : Node S T) : Prop :=
  Path m s p ∧ m.complete p.state = false

def ScanOK (s : S) (D f : Nat) (ts : List T) : Scan S T → Prop
  | .timeout => True
  | .more xs => ts.length ≤ f ∧ ∀ x ∈ xs, Good m s x
  | .hit x r => Path m s x ∧ m.complete x.state = true ∧
      x.script.length ≤ D ∧ r < f

omit [DecidableEq K] in
theorem scan_ok {s : S} {p : Node S T} (ok : Good m s p)
    {D : Nat} (lt : p.script.length < D) (pre ts : List T)
    (eq : m.candidates p.state = pre ++ ts) (f : Nat) :
    ScanOK m s D f ts (scan m p pre.length f ts) := by
  induction ts generalizing pre f with
  | nil => simp [scan,ScanOK]
  | cons t ts ih =>
    cases f with
    | zero => simp [scan,ScanOK]
    | succ f =>
      have rest := ih (pre ++ [t]) (by simpa using eq) f
      simp only [List.length_append,List.length_singleton] at rest
      rw [scan]
      cases e : m.step p.state t with
      | none =>
        cases hx : scan m p (pre.length+1) f ts <;>
          simp [hx,ScanOK] at rest ⊢ <;> grind
      | some u =>
        have path := Path.extend pre ts ok.1 ok.2 eq e
        dsimp only
        split
        next hc =>
          exact ⟨path,hc,by simpa [Node.child] using lt,Nat.lt_succ_self _⟩
        next hc =>
          have good : Good m s (p.child pre.length t u) :=
            ⟨path,Bool.eq_false_iff.mpr hc⟩
          cases hx : scan m p (pre.length+1) f ts <;>
            simp [hx,ScanOK,Scan.push] at rest ⊢ <;> grind


omit [DecidableEq K] in
theorem Cover.sub {h : List K} {xs ys : Q S T}
    (c : Cover m h ys xs) : ys ⊆ xs := by
  induction c with
  | nil => exact fun _ hx => hx
  | skip _ _ ih => exact fun _ hx => List.mem_cons_of_mem _ (ih hx)
  | keep _ ih =>
    intro x hx
    simp only [List.mem_cons] at hx ⊢
    exact hx.imp_right (fun h => ih h)

def Certified (s : S) (b : Budget) (r : Result S T) : Prop :=
  Path m s r.last ∧ m.complete r.last.state = true ∧
  r.last.script.length ≤ b.depth ∧ r.expansions ≤ b.expansions ∧ r.calls ≤ b.calls

theorem run_ok (mode : Policy) (s : S) (D e f : Nat) (h : List K) (q : Q S T)
    (ok : ∀ p ∈ q, Good m s p) (r : Result S T)
    (win : run m mode D e f h q = some r) :
    Certified m s ⟨D,e,f⟩ r := by
  induction e generalizing f h q r with
  | zero => simp [run] at win
  | succ e ih =>
    cases q with
    | nil => simp [run] at win
    | cons p ps =>
      rw [run] at win
      split at win
      next lt =>
        have hc := scan_ok m (ok p (by simp)) lt [] (m.candidates p.state) rfl f
        change ScanOK m s D f _ (expand m p f) at hc
        cases hx : expand m p f with
        | timeout => simp [hx] at win
        | hit x left =>
          simp only [hx,Option.some.injEq] at win
          subst r
          rw [hx] at hc
          obtain ⟨path,done,dep,_⟩ := hc
          exact ⟨path,done,dep,by simp,Nat.sub_le _ _⟩
        | more xs =>
          rw [hx] at hc
          obtain ⟨nle,children⟩ := hc
          simp only [hx,Option.map_eq_some_iff] at win
          obtain ⟨a,ha,rfl⟩ := win
          have nextOk : ∀ x ∈ ps ++ retain m mode ((keyOf m p :: h) ++ keys m ps) xs,
              Good m s x := by
            intro x hm
            rcases List.mem_append.mp hm with hp | hy
            · exact ok x (List.mem_cons_of_mem _ hp)
            · exact children x (Cover.sub m (cover_retain m mode _ xs) hy)
          obtain ⟨pa,da,dd,ee,cc⟩ := ih _ _ _ nextOk a ha
          exact ⟨pa,da,dd,Nat.succ_le_succ ee,by dsimp [Result.charge] at cc ⊢; omega⟩
      next => simp at win

/-- Every success is a genuine finite path in the model, inside all three limits.
This statement does not assume that the comparison is safe. -/
theorem certified (mode : Policy) (s : S) (b : Budget) (r : Result S T)
    (win : search m mode b s = some r) : Certified m s b r := by
  unfold search at win
  dsimp only at win
  split at win
  next hc =>
    simp only [Option.some.injEq] at win
    subst r
    exact ⟨.start,hc,Nat.zero_le _,Nat.zero_le _,Nat.zero_le _⟩
  next hc =>
    exact run_ok m mode s b.depth b.expansions b.calls [] [⟨s,[],[]⟩]
      (by intro x hx; simp at hx; subst x; exact ⟨.start,Bool.eq_false_iff.mpr hc⟩)
      r win

/-- Explicit script equality, depth equality and validity for both policies. -/
def Guarantee (s : S) (b : Budget) (full : Result S T) (mode : Policy) : Prop :=
  ∃ r, search m mode b s = some r ∧ Certified m s b r ∧
    r.last.script = full.last.script ∧ r.last.positions = full.last.positions ∧
    r.last.state = full.last.state ∧ r.last.script.length = full.last.script.length ∧
    r.expansions ≤ full.expansions ∧ r.calls ≤ full.calls

theorem theorem1_certified (law : Laws m) (s : S) (b : Budget) (r : Result S T)
    (win : search m .full b s = some r) :
    Certified m s b r ∧ Guarantee m s b r .sibling ∧ Guarantee m s b r .global := by
  have aux (mode : Policy) : Guarantee m s b r mode := by
    obtain ⟨a,ha,ea,na,ca⟩ := initial m law mode b s win
    exact ⟨a,ha,certified m mode s b a ha,by rw [ea],by rw [ea],
      by rw [ea],by rw [ea],na,ca⟩
  exact ⟨certified m .full s b r win,aux .sibling,aux .global⟩

-- Replay is independent of queue management and key comparisons.
def replay (s : S) : List T → Option S
  | [] => some s
  | t :: ts => (m.step s t).bind (fun u => replay u ts)

omit [DecidableEq K] in
theorem replay_append (s : S) (xs ys : List T) :
    replay m s (xs ++ ys) = (replay m s xs).bind (fun u => replay m u ys) := by
  induction xs generalizing s with
  | nil => rfl
  | cons t ts ih =>
    simp only [List.cons_append,replay]
    cases m.step s t with
    | none => rfl
    | some u => exact ih u

omit [DecidableEq K] in
theorem Path.replay_ok {s : S} {p : Node S T} (h : Path m s p) :
    replay m s p.script = some p.state ∧ p.positions.length = p.script.length := by
  induction h with
  | start => exact ⟨rfl,rfl⟩
  | extend pre post _ _ _ step ih =>
    simp [Node.child,replay_append,ih.1,ih.2,replay,step]

theorem replay_success (mode : Policy) (s : S) (b : Budget) (r : Result S T)
    (win : search m mode b s = some r) :
    replay m s r.last.script = some r.last.state ∧ m.complete r.last.state = true :=
  ⟨(Path.replay_ok m (certified m mode s b r win).1).1,
    (certified m mode s b r win).2.1⟩

-- Larger budgets cannot change an already returned first proof or its costs.
theorem run_stable (mode : Policy) (D e f : Nat) (h : List K) (q : Q S T)
    (r : Result S T) (win : run m mode D e f h q = some r)
    (D' E F : Nat) (hd : D ≤ D') (he : e ≤ E) (hf : f ≤ F) :
    run m mode D' E F h q = some r := by
  induction e generalizing f h q r E F with
  | zero => simp [run] at win
  | succ e ih =>
    cases q with
    | nil => simp [run] at win
    | cons p ps =>
      cases E with
      | zero => omega
      | succ E =>
        rw [run] at win ⊢
        split at win
        next lt =>
          rw [if_pos (Nat.lt_of_lt_of_le lt hd)]
          obtain ⟨d,rfl⟩ := Nat.exists_eq_add_of_le hf
          cases hx : expand m p f with
          | timeout => simp [hx] at win
          | hit x left =>
            have y : expand m p (f+d) = .hit x (left+d) :=
              (scan_hit_extra m p _ 0 f d x left hx).1
            simp only [hx,Option.some.injEq] at win
            rw [y,← win]
            simp; omega
          | more xs =>
            have y : expand m p (f+d) = .more xs :=
              (scan_more_extra m p _ 0 f d xs hx).1
            simp only [hx,Option.map_eq_some_iff] at win
            obtain ⟨a,ha,rfl⟩ := win
            rw [y]
            have next := ih _ _ _ _ ha E _
              (Nat.le_of_succ_le_succ he) (Nat.sub_le_sub_right hf _)
            simp only [next,Option.map_some]
        next => simp at win

theorem stable (mode : Policy) (s : S) (b c : Budget) (r : Result S T)
    (win : search m mode b s = some r)
    (hd : b.depth ≤ c.depth) (he : b.expansions ≤ c.expansions) (hf : b.calls ≤ c.calls) :
    search m mode c s = some r := by
  unfold search at win ⊢
  dsimp only at win ⊢
  split at win
  next h => rw [if_pos h]; exact win
  next h => rw [if_neg h]; exact run_stable m mode _ _ _ _ _ _ win _ _ _ hd he hf

/-- Missing limits impose no bound. Success has a finite witness even when
the search space is infinite. This definition makes no termination claim on failure. -/
structure Limits where
  depth : Option Nat := none
  expansions : Option Nat := none
  calls : Option Nat := none

def Limits.permits (lim : Limits) (b : Budget) : Prop :=
  (∀ n, lim.depth = some n → b.depth ≤ n) ∧
  (∀ n, lim.expansions = some n → b.expansions ≤ n) ∧
  (∀ n, lim.calls = some n → b.calls ≤ n)

def Finds (mode : Policy) (s : S) (lim : Limits) (r : Result S T) : Prop :=
  ∃ b, lim.permits b ∧ search m mode b s = some r

-- A successful finite witness is unique, by comparing two witnesses at
-- their componentwise maximum. In particular it cannot select a later proof.
theorem finds_unique (mode : Policy) (s : S) (lim : Limits) {r a : Result S T}
    (hr : Finds m mode s lim r) (ha : Finds m mode s lim a) : r = a := by
  obtain ⟨b,_,hb⟩ := hr
  obtain ⟨c,_,hc⟩ := ha
  let d : Budget := ⟨max b.depth c.depth,max b.expansions c.expansions,max b.calls c.calls⟩
  have eq₁ := stable m mode s b d r hb (Nat.le_max_left _ _)
    (Nat.le_max_left _ _) (Nat.le_max_left _ _)
  have eq₂ := stable m mode s c d a hc (Nat.le_max_right _ _)
    (Nat.le_max_right _ _) (Nat.le_max_right _ _)
  exact Option.some.inj (eq₁.symm.trans eq₂)

theorem theorem1_limits (law : Laws m) (s : S) (lim : Limits) (r : Result S T)
    (win : Finds m .full s lim r) :
    ∃ a g, Finds m .sibling s lim a ∧ Finds m .global s lim g ∧
      Preserves a r ∧ Preserves g r := by
  obtain ⟨b,hb,hw⟩ := win
  obtain ⟨a,ha,pa⟩ := initial m law .sibling b s hw
  obtain ⟨g,hg,pg⟩ := initial m law .global b s hw
  exact ⟨a,g,⟨b,hb,ha⟩,⟨b,hb,hg⟩,pa,pg⟩

/-- Direct interface to the paper. T is the given set of admissible tactics.
The premises are completion compatibility, Definition 2(i), Definition 2(ii),
and equality of the ordered lists. No simulation invariant is assumed. -/
theorem theorem1_paper
    (completeKey : ∀ s u, m.key s = m.key u → m.complete s = m.complete u)
    (sameFailure : ∀ s u, m.key s = m.key u → ∀ t : T,
      (m.step s t = none ↔ m.step u t = none))
    (sameNext : ∀ s u, m.key s = m.key u → ∀ (t : T) (v w : S),
      m.step s t = some v → m.step u t = some w → m.key v = m.key w)
    (ordered : ∀ s u, m.key s = m.key u → m.candidates s = m.candidates u)
    (s : S) (b : Budget) (r : Result S T)
    (win : search m .full b s = some r) :
    Certified m s b r ∧ Guarantee m s b r .sibling ∧ Guarantee m s b r .global := by
  apply theorem1_certified m _ s b r win
  refine ⟨completeKey,ordered,?_⟩
  intro x y h t _
  have agree := sameFailure x y h t
  cases hx : m.step x t with
  | none => rw [agree.mp hx]
  | some v =>
    cases hy : m.step y t with
    | none => have bad := agree.mpr hy; rw [hx] at bad; contradiction
    | some w => simp only [Option.map_some,sameNext x y h t v w hx hy]

#print axioms theorem1_paper

#print axioms replay_success
#print axioms stable
#print axioms finds_unique
#print axioms theorem1_limits

#print axioms theorem1
#print axioms certified
#print axioms theorem1_certified

end FirstProof
