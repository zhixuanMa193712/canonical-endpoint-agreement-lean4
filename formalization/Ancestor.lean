import Weaker

/-! A path-local ancestor check for first-occurrence BFS, in the order used
by Exp71. The path is reconstructed from the stored script. Its deterministic
replay defines the same mathematical list as caching states along that path.
Only the candidate scans count towards the abstract tactic budget. -/
namespace FirstProof.Ancestor
open FirstProof.Weak
variable {S T K A B : Type} (m : Model S T K)

-- States at the strict prefixes of a reachable script, earliest first.
def before (s : S) : List T → List S
  | [] => []
  | t :: ts => s :: match m.step s t with
    | none => []
    | some u => before u ts

theorem before_snoc (s : S) (ts : List T) (t : T) (u : S)
    (h : replay m s ts = some u) :
    before m s (ts ++ [t]) = before m s ts ++ [u] := by
  induction ts generalizing s with
  | nil =>
    simp [replay] at h
    subst u
    simp [before]
    cases m.step s t <;> rfl
  | cons a ts ih =>
    cases e : m.step s a with
    | none => simp [replay,e] at h
    | some b =>
      simp [replay,e] at h
      simp [before,e,ih b h]

def Refines (ak : S → A) := ∀ x y, ak x = ak y → m.key x = m.key y

def Tracked (root : S) (h : List K) (p : Node S T) :=
  Good m root p ∧ ∀ s ∈ before m root p.script, m.key s ∈ h

-- All children of one nonwinning expansion really do extend that parent.
theorem extends_script (p : Node S T) (ts : List T) (i f : Nat)
    (xs : Q S T) (h : scan m p i f ts = .more xs) :
    ∀ x ∈ xs, ∃ t, x.script = p.script ++ [t] := by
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
          intro x hx
          rcases List.mem_cons.mp hx with rfl | hx
          · exact ⟨t,rfl⟩
          · exact ih _ _ _ r x hx

-- Given an ordinary queue cover, filter the left side and optionally
-- the right side. A removed representative must already be covered by h.
theorem filtered (keep : Node S T → Bool) (both : Bool)
    {h : List K} {ys xs : Q S T} (c : Cover m h ys xs)
    (old : ∀ x, keep x = false → keyOf m x ∈ h) :
    Cover m h (ys.filter keep) (if both then xs.filter keep else xs) := by
  induction c with
  | nil => cases both <;> exact .nil
  | @skip h x ys xs seen tail ih =>
    have cv := ih old
    cases both <;> cases e : keep x <;> simp [e] at cv ⊢
    all_goals first | exact cv | exact .skip seen cv
  | @keep h x ys xs tail ih =>
    have cv := ih (fun y e => List.mem_cons_of_mem _ (old y e))
    cases e : keep x with
    | true =>
      cases both <;> simp [e] at cv ⊢ <;> exact .keep cv
    | false =>
      have seen := old x e
      have sub : keyOf m x :: h ⊆ h := by
        intro k hk
        rcases List.mem_cons.mp hk with rfl | a
        · exact seen
        · exact a
      have rest := Cover.weaken m cv sub
      cases both <;> simp [e] at rest ⊢
      · exact .skip seen rest
      · exact rest

variable (ak : S → A) [DecidableEq A] (root : S)

-- Check the child against all strict ancestors, including its parent.
def passes (p x : Node S T) : Bool :=
  decide (ak x.state ∉ (p.state :: before m root p.script).map ak)

theorem rejected (fine : Refines m ak) {p : Node S T} {h : List K}
    (ok : Tracked m root h p) (x : Node S T) (e : passes m ak root p x = false) :
    keyOf m x ∈ keyOf m p :: h := by
  simp [passes] at e
  by_cases eq : ak x.state = ak p.state
  · exact List.mem_cons.mpr (.inl (fine _ _ eq))
  · obtain ⟨s,hs,he⟩ := e eq
    unfold keyOf
    rw [← fine _ _ he]
    exact List.mem_cons_of_mem _ (ok.2 s hs)

variable [DecidableEq K]

def batch (enabled : Bool) (mode : Policy) (p : Node S T)
    (seen : List K) (xs : Q S T) : Q S T :=
  let ys := retain m mode seen xs
  if enabled then ys.filter (passes m ak root p) else ys

-- Same immediate terminal test and cost accounting as FirstProof.run.
def run (enabled : Bool) (mode : Policy) (depth : Nat) :
    Nat → Nat → List K → Q S T → Option (Result S T)
  | 0, _, _, _ => none
  | _+1, _, _, [] => none
  | e+1, f, hist, p :: ps =>
    if p.script.length < depth then
      match expand m p f with
      | .timeout => none
      | .hit x left => some ⟨x, 1, f-left⟩
      | .more xs =>
        let h := keyOf m p :: hist
        let ys := batch m ak root enabled mode p (h ++ keys m ps) xs
        let n := (m.candidates p.state).length
        (run enabled mode depth e (f-n) h (ps ++ ys)).map (fun r => r.charge n)
    else none

def search (enabled : Bool) (mode : Policy) (b : Budget) : Option (Result S T) :=
  let p : Node S T := ⟨root, [], []⟩
  if m.complete root then some ⟨p,0,0⟩
  else run m ak root enabled mode b.depth b.expansions b.calls [] [p]

theorem off_run (mode : Policy) (D e f : Nat) (h : List K) (xs : Q S T) :
    run m ak root false mode D e f h xs = FirstProof.run m mode D e f h xs := by
  induction e generalizing f h xs with
  | zero => simp [run,FirstProof.run]
  | succ e ih =>
    cases xs with
    | nil => simp [run,FirstProof.run]
    | cons p ps =>
      rw [run, FirstProof.run]
      split
      · cases expand m p f <;> simp [batch,ih]
      · rfl

theorem off (mode : Policy) (b : Budget) :
    search m ak root false mode b = FirstProof.search m mode b root := by
  simp [search,FirstProof.search,off_run]

theorem batch_sub (enabled : Bool) (mode : Policy) (p : Node S T) (h : List K)
    (xs : Q S T) : batch m ak root enabled mode p h xs ⊆ xs := by
  intro x hx
  apply Cover.sub m (cover_retain m mode h xs)
  cases enabled with
  | false => exact hx
  | true => exact (List.mem_filter.mp hx).1

theorem tracked_next {p : Node S T} {ps xs : Q S T} {h : List K} {f : Nat}
    (mode : Policy) (ok : ∀ x ∈ p :: ps, Tracked m root h x)
    (hx : expand m p f = .more xs) :
    ∀ x ∈ ps ++ batch m ak root true mode p ((keyOf m p :: h) ++ keys m ps) xs,
      Tracked m root (keyOf m p :: h) x := by
  have good := ok p (by simp)
  have hc := scan_ok m good.1 (Nat.lt_succ_self _) [] (m.candidates p.state) rfl f
  change ScanOK m root _ f _ (expand m p f) at hc
  rw [hx] at hc
  intro x mem
  rcases List.mem_append.mp mem with h1 | h2
  · obtain ⟨g,anc⟩ := ok x (List.mem_cons_of_mem _ h1)
    exact ⟨g,fun s hs => List.mem_cons_of_mem _ (anc s hs)⟩
  · have mem' := batch_sub m ak root true mode p _ xs h2
    obtain ⟨t,ht⟩ := extends_script m p _ 0 f xs hx x mem'
    refine ⟨hc.2 x mem',?_⟩
    intro s hs
    rw [ht,before_snoc m root _ t p.state (Path.replay_ok m good.1.1).1] at hs
    rcases List.mem_append.mp hs with old | last
    · exact List.mem_cons_of_mem _ (good.2 s old)
    · have := List.mem_singleton.mp last
      subst s
      exact List.mem_cons_self ..

variable (π : K → B)

theorem batch_cover (fine : Refines m ak) (both : Bool) (mode : Policy)
    (h : List K) (p : Node S T) (qs zs : Q S T) (ok : Tracked m root h p) :
    Cover (view m π) ((keyOf m p :: h).map π ++ keys (view m π) qs)
      (batch m ak root true mode p ((keyOf m p :: h) ++ keys m qs) zs)
      (if both then zs.filter (passes m ak root p) else zs) := by
  apply filtered _ (passes m ak root p) both (retained m π mode (keyOf m p :: h) qs zs)
  intro x e
  exact List.mem_append_left _ (List.mem_map_of_mem (rejected m ak root fine ok x e))

theorem closed_next (law : Transfer m π) (fine : Refines m ak) (mode : Policy)
    {h : List K} {p : Node S T} {qs zs : Q S T} {f : Nat}
    (inv : Closed (view m π) (h.map π) (p :: qs)) (ok : Tracked m root h p)
    (hx : expand m p f = .more zs) :
    Closed (view m π) ((keyOf m p :: h).map π)
      (qs ++ batch m ak root true mode p ((keyOf m p :: h) ++ keys m qs) zs) := by
  have prev := Weak.advance m π law inv mode ok.1.2 hx
  have sub := Cover.known _ (batch_cover m ak root π fine false mode h p qs zs ok)
  intro y hy
  obtain ⟨fuel,ys,he,known⟩ := prev y hy
  refine ⟨fuel,ys,he,?_⟩
  intro k hk
  have hh := known k hk
  simp only [keys,List.map_append,List.mem_append] at hh ⊢
  rcases hh with old | pending | child
  · exact .inl old
  · exact .inr (.inl pending)
  · obtain ⟨x,mem,rfl⟩ := List.mem_map.mp child
    have mem' := Cover.sub m (cover_retain m mode _ zs) mem
    have hit := sub (List.mem_map_of_mem (f := keyOf (view m π)) mem')
    simp only [keys,List.mem_append] at hit
    exact hit.elim (fun a => a.elim Or.inl (fun b => .inr (.inl b))) (fun c => .inr (.inr c))

theorem simulate (law : Transfer m π) (fine : Refines m ak) (both : Bool) (mode : Policy) (D e : Nat)
    {E f F : Nat} {oldHist h : List K} {ys xs : Q S T} {r : Result S T}
    (eLe : e ≤ E) (fLe : f ≤ F) (cov : Cover (view m π) (h.map π) ys xs)
    (inv : Closed (view m π) (h.map π) ys)
    (ok : ∀ x ∈ ys, Tracked m root h x)
    (win : run m ak root both .full D e f oldHist xs = some r) :
    ∃ r', run m ak root true mode D E F h ys = some r' ∧ Preserves r' r := by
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
          obtain ⟨zs, hz | ⟨hz,sub⟩⟩ := replay_history _ inv seen f
          · rw [expand_view] at hz
            simp [hz] at win
          · rw [expand_view] at hz
            simp only [hz,batch,retain,Option.map_eq_some_iff] at win
            obtain ⟨a,ha,rfl⟩ := win
            have skipped : keys (view m π) (if both then zs.filter (passes m ak root p) else zs)
                ⊆ h.map π ++ keys (view m π) ys := by
              intro k hk
              obtain ⟨x,mem,rfl⟩ := List.mem_map.mp hk
              apply sub
              apply List.mem_map_of_mem
              split at mem
              · exact (List.mem_filter.mp mem).1
              · exact mem
            obtain ⟨b,hb,hba⟩ := ih (by omega : e ≤ E)
              (Nat.le_trans (Nat.sub_le _ _) fLe)
              (Cover.skipSuffix _ tail _ skipped) inv ok ha
            refine ⟨b,hb,?_⟩
            unfold Preserves Result.charge at *
            simp only at *
            exact ⟨hba.1, by omega, by omega⟩
        | keep tail =>
          rename_i qs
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
              simp only [hx,batch,retain,Option.map_eq_some_iff] at win
              obtain ⟨a,ha,rfl⟩ := win
              have front := ok p (by simp)
              have nxt := closed_next m ak root π law fine mode inv front hx
              have nextOk := tracked_next m ak root mode ok hx
              have cv := Cover.append _ tail (batch_cover m ak root π fine both mode h p qs zs front)
              obtain ⟨b,hb,hba⟩ := ih (h := keyOf m p :: h) (Nat.le_of_succ_le_succ eLe)
                (Nat.sub_le_sub_right (Nat.le_add_right f d) _) cv nxt nextOk ha
              rw [y]
              simp only [hb,Option.map_some]
              exact ⟨_,rfl,hba.1,Nat.succ_le_succ hba.2.1,
                Nat.add_le_add_right hba.2.2 _⟩
      next => simp at win


/-- Specialize the simulation to the initial queues. -/
theorem initial (law : Transfer m π) (fine : Refines m ak) (both : Bool) (mode : Policy) (b : Budget)
    {r : Result S T} (win : search m ak root both .full b = some r) :
    ∃ a, search m ak root true mode b = some a ∧ Preserves a r := by
  unfold search at win ⊢
  dsimp only at win ⊢
  split at win
  next h =>
    rw [if_pos h]
    exact ⟨r,win,rfl,Nat.le_refl _,Nat.le_refl _⟩
  next h =>
    rw [if_neg h]
    exact simulate m ak root π law fine both mode _ _ (Nat.le_refl _) (Nat.le_refl _)
      (cover_self _ [] _) (by intro p hp; simp at hp) (by
        intro x hx
        simp at hx
        subst x
        exact ⟨⟨.start,Bool.eq_false_iff.mpr h⟩,by simp [before]⟩) win

theorem run_ok (enabled : Bool) (mode : Policy) (D e f : Nat) (h : List K) (q : Q S T)
    (ok : ∀ p ∈ q, Good m root p) (r : Result S T)
    (win : run m ak root enabled mode D e f h q = some r) :
    Certified m root ⟨D,e,f⟩ r := by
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
        change ScanOK m root D f _ (expand m p f) at hc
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
          have nextOk : ∀ x ∈ ps ++ batch m ak root enabled mode p ((keyOf m p :: h) ++ keys m ps) xs,
              Good m root x := by
            intro x hm
            rcases List.mem_append.mp hm with hp | hy
            · exact ok x (List.mem_cons_of_mem _ hp)
            · exact children x (batch_sub m ak root enabled mode p _ xs hy)
          obtain ⟨pa,da,dd,ee,cc⟩ := ih _ _ _ nextOk a ha
          exact ⟨pa,da,dd,Nat.succ_le_succ ee,by dsimp [Result.charge] at cc ⊢; omega⟩
      next => simp at win

/-- Every success is a genuine finite path in the model, inside all three limits.
This statement does not assume that the comparison is safe. -/
theorem certified (enabled : Bool) (mode : Policy) (b : Budget) (r : Result S T)
    (win : search m ak root enabled mode b = some r) : Certified m root b r := by
  unfold search at win
  dsimp only at win
  split at win
  next hc =>
    simp only [Option.some.injEq] at win
    subst r
    exact ⟨.start,hc,Nat.zero_le _,Nat.zero_le _,Nat.zero_le _⟩
  next hc =>
    exact run_ok m ak root enabled mode b.depth b.expansions b.calls [] [⟨root,[],[]⟩]
      (by intro x hx; simp at hx; subst x; exact ⟨.start,Bool.eq_false_iff.mpr hc⟩)
      r win

/-- Explicit script equality, depth equality and validity for both policies. -/
def Guarantee (b : Budget) (full : Result S T) (mode : Policy) : Prop :=
  ∃ r, search m ak root true mode b = some r ∧ Certified m root b r ∧
    r.last.script = full.last.script ∧ r.last.positions = full.last.positions ∧
    r.last.state = full.last.state ∧ r.last.script.length = full.last.script.length ∧
    r.expansions ≤ full.expansions ∧ r.calls ≤ full.calls

theorem replay_success (enabled : Bool) (mode : Policy) (b : Budget) (r : Result S T)
    (win : search m ak root enabled mode b = some r) :
    replay m root r.last.script = some r.last.state ∧ m.complete r.last.state = true :=
  ⟨(Path.replay_ok m (certified m ak root enabled mode b r win).1).1,
    (certified m ak root enabled mode b r win).2.1⟩

/-- With both=true, the baseline also checks ancestors (Exp71).
With both=false, it is exactly the original unfiltered full search.
The three compared policies always perform ancestor checking. -/
def Conclusion (both : Bool) (b : Budget) (r : Result S T) : Prop :=
  search m ak root both .full b = some r →
    Certified m root b r ∧ Guarantee m ak root b r .full ∧
    Guarantee m ak root b r .sibling ∧ Guarantee m ak root b r .global

theorem conclusion (law : Transfer m π) (fine : Refines m ak)
    (both : Bool) (b : Budget) (r : Result S T) :
    Conclusion m ak root both b r := by
  intro win
  have aux (mode : Policy) : Guarantee m ak root b r mode := by
    obtain ⟨a,ha,ea,na,ca⟩ := initial m ak root π law fine both mode b win
    exact ⟨a,ha,certified m ak root true mode b a ha,by rw [ea],by rw [ea],
      by rw [ea],by rw [ea],na,ca⟩
  exact ⟨certified m ak root both .full b r win,aux .full,aux .sibling,aux .global⟩

omit [DecidableEq K] in
theorem safety_transfer (law : Laws m) : Transfer m id := by
  refine ⟨law.completion,?_⟩
  rintro x y eq v ⟨t,ht,hv⟩
  have hx : t ∈ m.candidates x := by rw [law.ordered _ _ eq]; exact ht
  have st := law.safe x y eq t hx
  rw [hv] at st
  cases hw : m.step x t with
  | none => simp [hw] at st
  | some w =>
    simp [hw] at st
    exact .inr ⟨w,⟨t,hx,hw⟩,st⟩

theorem theorem1 (law : Laws m) (fine : Refines m ak)
    (both : Bool) (b : Budget) (r : Result S T) :
    Conclusion m ak root both b r :=
  conclusion m ak root id (safety_transfer m law) fine both b r

theorem theorem2
    (done : ∀ x y, m.key x = m.key y → m.complete x = m.complete y)
    (order : ∀ x y, m.key x = m.key y → m.candidates x = m.candidates y)
    (safe : IdleSafe m) (fine : Refines m ak) (both : Bool) (b : Budget) (r : Result S T) :
    Conclusion m ak root both b r :=
  conclusion m ak root id (idle_transfer m done order safe) fine both b r

theorem proposition1 (sound : SoundKey m m.key) (fine : Refines m ak)
    (both : Bool) (b : Budget) (r : Result S T) :
    Conclusion m ak root both b r :=
  conclusion m ak root (classOf m) (behavior_transfer m sound) fine both b r

/-- The case where the same key is used throughout. -/
theorem same_key (law : Laws m) (b : Budget) (r : Result S T)
    (win : search m m.key root true .full b = some r) :
    Guarantee m m.key root b r .sibling ∧ Guarantee m m.key root b r .global :=
  (theorem1 m m.key root law (fun _ _ e => e) true b r win).2.2

/-- Ancestor checking by itself preserves a successful unfiltered run. -/
theorem ancestor_only (law : Laws m) (fine : Refines m ak) (b : Budget)
    (r : Result S T) (win : FirstProof.search m .full b root = some r) :
    Guarantee m ak root b r .full :=
  (theorem1 m ak root law fine false b r (by rw [off]; exact win)).2.1

-- With global duplicate detection every ancestor is already in the seen set.
omit [DecidableEq A] in
theorem fresh_unseen (h : List K) (xs : Q S T) :
    ∀ x ∈ fresh m h xs, keyOf m x ∉ h := by
  induction xs generalizing h with
  | nil => simp [fresh]
  | cons y ys ih =>
    rw [fresh]
    split
    · exact ih _
    next hn =>
      intro x mem
      rcases List.mem_cons.mp mem with rfl | mem
      · exact hn
      · exact fun bad => ih _ _ mem (List.mem_cons_of_mem _ bad)

theorem global_batch (fine : Refines m ak) {h : List K} {p : Node S T}
    (ok : Tracked m root h p) (qs xs : Q S T) :
    batch m ak root true .global p ((keyOf m p :: h) ++ keys m qs) xs =
    retain m .global ((keyOf m p :: h) ++ keys m qs) xs := by
  simp only [batch,if_true,retain]
  apply List.filter_eq_self.mpr
  intro x mem
  cases e : passes m ak root p x with
  | true => rfl
  | false =>
    exact False.elim (fresh_unseen m _ xs x mem
      (List.mem_append_left _ (rejected m ak root fine ok x e)))

theorem global_run (fine : Refines m ak) (D e f : Nat) (h : List K) (xs : Q S T)
    (ok : ∀ x ∈ xs, Tracked m root h x) :
    run m ak root true .global D e f h xs = FirstProof.run m .global D e f h xs := by
  induction e generalizing f h xs with
  | zero => simp [run,FirstProof.run]
  | succ e ih =>
    cases xs with
    | nil => simp [run,FirstProof.run]
    | cons p ps =>
      rw [run, FirstProof.run]
      split
      · cases hx : expand m p f with
        | timeout => rfl
        | hit => rfl
        | more zs =>
          dsimp only
          rw [ih _ _ _ (tracked_next m ak root .global ok hx),
            global_batch m ak root fine (ok p (by simp)) ps zs]
      · rfl

/-- Equality includes failure. No safety or identical candidate assumption. -/
theorem global_eq (fine : Refines m ak) (b : Budget) :
    search m ak root true .global b = FirstProof.search m .global b root := by
  unfold search FirstProof.search
  dsimp only
  split
  · rfl
  next h =>
    apply global_run m ak root fine
    intro x hx
    simp at hx
    subst x
    exact ⟨⟨.start,Bool.eq_false_iff.mpr h⟩,by simp [before]⟩

theorem run_stable (enabled : Bool) (mode : Policy) (D e f : Nat) (h : List K) (q : Q S T)
    (r : Result S T) (win : run m ak root enabled mode D e f h q = some r)
    (D' E F : Nat) (hd : D ≤ D') (he : e ≤ E) (hf : f ≤ F) :
    run m ak root enabled mode D' E F h q = some r := by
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

theorem stable (enabled : Bool) (mode : Policy) (b c : Budget) (r : Result S T)
    (win : search m ak root enabled mode b = some r)
    (hd : b.depth ≤ c.depth) (he : b.expansions ≤ c.expansions) (hf : b.calls ≤ c.calls) :
    search m ak root enabled mode c = some r := by
  unfold search at win ⊢
  dsimp only at win ⊢
  split at win
  next h => rw [if_pos h]; exact win
  next h => rw [if_neg h]; exact run_stable m ak root enabled mode _ _ _ _ _ _ win _ _ _ hd he hf

def Finds (enabled : Bool) (mode : Policy) (lim : Limits) (r : Result S T) : Prop :=
  ∃ b, lim.permits b ∧ search m ak root enabled mode b = some r

-- A successful finite witness is unique, by comparing two witnesses at
-- their componentwise maximum. In particular it cannot select a later proof.
theorem finds_unique (enabled : Bool) (mode : Policy) (lim : Limits) {r a : Result S T}
    (hr : Finds m ak root enabled mode lim r) (ha : Finds m ak root enabled mode lim a) : r = a := by
  obtain ⟨b,_,hb⟩ := hr
  obtain ⟨c,_,hc⟩ := ha
  let d : Budget := ⟨max b.depth c.depth,max b.expansions c.expansions,max b.calls c.calls⟩
  have eq₁ := stable m ak root enabled mode b d r hb (Nat.le_max_left _ _)
    (Nat.le_max_left _ _) (Nat.le_max_left _ _)
  have eq₂ := stable m ak root enabled mode c d a hc (Nat.le_max_right _ _)
    (Nat.le_max_right _ _) (Nat.le_max_right _ _)
  exact Option.some.inj (eq₁.symm.trans eq₂)

theorem limits (law : Transfer m π) (fine : Refines m ak) (both : Bool)
    (lim : Limits) (r : Result S T) (win : Finds m ak root both .full lim r)
    (mode : Policy) :
    ∃ a, Finds m ak root true mode lim a ∧ Preserves a r := by
  obtain ⟨b,permitted,hw⟩ := win
  obtain ⟨a,ha,pa⟩ := initial m ak root π law fine both mode b hw
  exact ⟨a,⟨b,permitted,ha⟩,pa⟩

#print axioms limits
#print axioms finds_unique
#print axioms theorem1
#print axioms theorem2
#print axioms proposition1
#print axioms same_key
#print axioms ancestor_only
#print axioms global_eq
#print axioms replay_success
end FirstProof.Ancestor
