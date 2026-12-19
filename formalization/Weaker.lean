import Theorem1

/-! Sections 2.4–2.5 and Appendices A.1–A.2.
The executable search always uses m.key. The auxiliary projection is used
only for the simulation invariant. -/
namespace FirstProof
namespace Weak
variable {S T K B : Type} (m : Model S T K) (π : K → B)

def view : Model S T B := { m with key := π ∘ m.key }

def Edge (x y : S) := ∃ t ∈ m.candidates x, m.step x t = some y

structure Transfer : Prop where
  done : ∀ x y, π (m.key x) = π (m.key y) → m.complete x = m.complete y
  move : ∀ x y, π (m.key x) = π (m.key y) → ∀ v, Edge m y v →
    π (m.key v) = π (m.key x) ∨ ∃ w, Edge m x w ∧ π (m.key w) = π (m.key v)

-- Characterize an entire nonwinning scan by its successful children.
theorem scan_spec (p : Node S T) (ts : List T) (i f : Nat) (P : S → Prop) :
    (∃ xs, scan m p i f ts = .more xs ∧ ∀ x ∈ xs, P x.state) ↔
    ts.length ≤ f ∧ ∀ t ∈ ts, ∀ u, m.step p.state t = some u →
      m.complete u = false ∧ P u := by
  induction ts generalizing i f with
  | nil => simp [scan]
  | cons t ts ih =>
    cases f with
    | zero => simp [scan]
    | succ f =>
      rw [scan]
      have h := ih (i+1) f
      cases e : m.step p.state t with
      | none =>
        simp only [List.length_cons,Nat.succ_le_succ_iff,List.mem_cons] at *
        grind
      | some u =>
        cases c : m.complete u with
        | true =>
          simp only [List.mem_cons] at *
          grind
        | false =>
          cases r : scan m p (i+1) f ts <;>
            simp [r,c,e,Scan.push,Node.child] at h ⊢ <;> grind

theorem keys_view (xs : Q S T) :
    keys (view m π) xs = (keys m xs).map π := by
  simp [keys,keyOf,view,Function.comp_def]

theorem lift_cover {h : List K} {xs ys : Q S T} (c : Cover m h ys xs) :
    Cover (view m π) (h.map π) ys xs := by
  induction c with
  | nil => exact .nil
  | skip hx _ ih => exact .skip (List.mem_map_of_mem hx) ih
  | keep _ ih => exact .keep ih

variable [DecidableEq K]
theorem retained (mode : Policy) (h : List K) (ps zs : Q S T) :
    Cover (view m π) (h.map π ++ keys (view m π) ps)
      (retain m mode (h ++ keys m ps) zs) zs := by
  rw [keys_view, ← List.map_append]
  exact lift_cover m π (cover_retain m mode _ _)

-- The projection changes neither the tactics executed nor their costs.
omit [DecidableEq K] in
theorem scan_view (p : Node S T) (ts : List T) (i f : Nat) :
    scan (view m π) p i f ts = scan m p i f ts := by
  induction ts generalizing i f with
  | nil => simp [scan]
  | cons t ts ih =>
    cases f with
    | zero => rfl
    | succ f =>
      rw [scan,scan,ih]
      rfl

omit [DecidableEq K] in
theorem expand_view (p : Node S T) (f : Nat) :
    expand (view m π) p f = expand m p f := scan_view m π p _ 0 f

theorem advance (law : Transfer m π) {h : List K} {p : Node S T} {ps : Q S T}
    (inv : Closed (view m π) (h.map π) (p :: ps)) (mode : Policy)
    (openP : m.complete p.state = false) {f : Nat} {xs : Q S T}
    (hx : expand m p f = .more xs) :
    Closed (view m π) ((keyOf m p :: h).map π)
      (ps ++ retain m mode ((keyOf m p :: h) ++ keys m ps) xs) := by
  let M := view m π
  let q := ps ++ retain m mode ((keyOf m p :: h) ++ keys m ps) xs
  let known := (keyOf m p :: h).map π ++ keys M q
  intro y hy
  rcases List.mem_cons.mp hy with eq | old
  · let P := fun s => π (m.key s) ∈ known
    have self : P p.state := List.mem_append_left _ (List.mem_cons_self ..)
    have children : ∀ x ∈ xs, P x.state := by
      intro x mem
      have hh := Cover.known _ (retained m π mode (keyOf m p :: h) ps xs)
        (List.mem_map_of_mem (f := keyOf M) mem)
      unfold P known q
      simpa only [M,keys,List.map_append,List.append_assoc] using hh
    have spec := ((scan_spec m p _ 0 f P).mp ⟨xs,hx,children⟩).2
    have both (v : S) (hv : Edge m y.state v) : m.complete v = false ∧ P v := by
      rcases law.move p.state y.state eq.symm v hv with idle | ⟨w,⟨t,ht,hw⟩,same⟩
      · exact ⟨(law.done _ _ idle).trans openP,by unfold P; rw [idle]; exact self⟩
      · obtain ⟨c,k⟩ := spec t ht w hw
        exact ⟨(law.done _ _ same.symm).trans c,by unfold P; rw [← same]; exact k⟩
    let ts := m.candidates y.state
    obtain ⟨ys,he,sub⟩ := (scan_spec m y ts 0 ts.length P).mpr
      ⟨Nat.le_refl _,fun t ht u hu => both u ⟨t,ht,hu⟩⟩
    refine ⟨ts.length,ys,by rw [expand_view]; exact he,?_⟩
    intro k hk
    obtain ⟨x,mem,rfl⟩ := List.mem_map.mp hk
    exact sub x mem
  · obtain ⟨g,ys,he,sub⟩ := inv y old
    refine ⟨g,ys,he,?_⟩
    intro k hk
    have hh := sub k hk
    simp only [keys,List.map_cons,List.map_append,List.mem_append,List.mem_cons] at hh ⊢
    change k ∈ h.map π ∨ k = π (keyOf m p) ∨ _ at hh
    grind only

theorem simulate (law : Transfer m π) (mode : Policy) (D e : Nat)
    {E f F : Nat} {oldHist h : List K} {ys xs : Q S T} {r : Result S T}
    (eLe : e ≤ E) (fLe : f ≤ F) (cov : Cover (view m π) (h.map π) ys xs)
    (inv : Closed (view m π) (h.map π) ys)
    (ok : ∀ x ∈ ys, m.complete x.state = false)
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
          obtain ⟨zs, hz | ⟨hz,sub⟩⟩ := replay_history _ inv seen f
          · rw [expand_view] at hz
            simp [hz] at win
          · rw [expand_view] at hz
            simp only [hz,retain,Option.map_eq_some_iff] at win
            obtain ⟨a,ha,rfl⟩ := win
            obtain ⟨b,hb,hba⟩ := ih (by omega : e ≤ E)
              (Nat.le_trans (Nat.sub_le _ _) fLe)
              (Cover.skipSuffix _ tail zs sub) inv ok ha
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
              simp only [hx,retain,Option.map_eq_some_iff] at win
              obtain ⟨a,ha,rfl⟩ := win
              have nxt := advance m π law inv mode (ok p (by simp)) hx
              have zsOpen := ((scan_spec m p (m.candidates p.state) 0 f
                (fun _ => True)).mp ⟨zs,hx,by simp⟩).2
              have good := (scan_spec m p (m.candidates p.state) 0 f
                (fun x => m.complete x = false)).mpr
                ⟨cost,fun t ht u hu => ⟨(zsOpen t ht u hu).1,(zsOpen t ht u hu).1⟩⟩
              obtain ⟨us,hu,hop⟩ := good
              have eq := Scan.more.inj (hu.symm.trans hx)
              subst us
              have nextOk : ∀ x ∈ qs ++ retain m mode ((keyOf m p :: h) ++ keys m qs) zs,
                  m.complete x.state = false := by
                intro x mem
                rcases List.mem_append.mp mem with h1 | h2
                · exact ok x (List.mem_cons_of_mem _ h1)
                · exact hop x (Cover.sub m (cover_retain m mode _ zs) h2)
              have cv := Cover.append _ tail (retained m π mode (keyOf m p :: h) qs zs)
              obtain ⟨b,hb,hba⟩ := ih (h := keyOf m p :: h) (Nat.le_of_succ_le_succ eLe)
                (Nat.sub_le_sub_right (Nat.le_add_right f d) _) cv nxt nextOk ha
              rw [y]
              simp only [hb,Option.map_some]
              exact ⟨_,rfl,hba.1,Nat.succ_le_succ hba.2.1,
                Nat.add_le_add_right hba.2.2 _⟩
      next => simp at win


/-- Specialize the simulation to the initial queues. -/
theorem initial (law : Transfer m π) (mode : Policy) (b : Budget) (s : S)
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
    exact simulate m π law mode _ _ (Nat.le_refl _) (Nat.le_refl _)
      (cover_self _ [] _) (by intro p hp; simp at hp) (by simpa using Bool.eq_false_iff.mpr h) win

theorem conclusion (law : Transfer m π) (s : S) (b : Budget) (r : Result S T)
    (win : search m .full b s = some r) :
    Certified m s b r ∧ Guarantee m s b r .sibling ∧ Guarantee m s b r .global := by
  have aux (mode : Policy) : Guarantee m s b r mode := by
    obtain ⟨a,ha,ea,na,ca⟩ := initial m π law mode b s win
    exact ⟨a,ha,certified m mode s b a ha,by rw [ea],by rw [ea],
      by rw [ea],by rw [ea],na,ca⟩
  exact ⟨certified m .full s b r win,aux .sibling,aux .global⟩

end Weak
open Weak
variable {S T K : Type} (m : Model S T K)

/-- Definition of safety up to idle steps, with both orientations of (iii). -/
def IdleSafe : Prop := ∀ x y, m.key x = m.key y → ∀ t : T,
  match m.step x t, m.step y t with
  | none, none => True
  | some u, some v => m.key u = m.key v
  | some u, none => m.key u = m.key x
  | none, some v => m.key v = m.key y

theorem idle_transfer
    (done : ∀ x y, m.key x = m.key y → m.complete x = m.complete y)
    (order : ∀ x y, m.key x = m.key y → m.candidates x = m.candidates y)
    (safe : IdleSafe m) : Transfer m id := by
  refine ⟨done,?_⟩
  rintro x y eq v ⟨t,ht,hv⟩
  have h := safe x y eq t
  rw [hv] at h
  cases e : m.step x t with
  | none =>
    rw [e] at h
    exact .inl (Eq.trans h (Eq.symm eq))
  | some w =>
    rw [e] at h
    exact .inr ⟨w,⟨t,by rw [order x y eq]; exact ht,e⟩,h⟩

theorem theorem2 [DecidableEq K]
    (done : ∀ x y, m.key x = m.key y → m.complete x = m.complete y)
    (order : ∀ x y, m.key x = m.key y → m.candidates x = m.candidates y)
    (safe : IdleSafe m) (s : S) (b : Budget) (r : Result S T)
    (win : search m .full b s = some r) :
    Certified m s b r ∧ Guarantee m s b r .sibling ∧ Guarantee m s b r .global :=
  conclusion m id (idle_transfer m done order safe) s b r win

/-- Each list index selects the tactic from its own state. Outside the list,
both sides are none by length equality. -/
def atPos (s : S) (i : Nat) := (m.candidates s)[i]?.bind (m.step s)

def MatchStep (R : S → S → Prop) : Option S → Option S → Prop
  | none, none => True
  | some u, some v => R u v
  | _, _ => False

structure Bisim (R : S → S → Prop) : Prop where
  done : ∀ x y, R x y → m.complete x = m.complete y
  len : ∀ x y, R x y → (m.candidates x).length = (m.candidates y).length
  step : ∀ x y, R x y → ∀ i, MatchStep R (atPos m x i) (atPos m y i)

def Beh (x y : S) := ∃ R, Bisim m R ∧ R x y

theorem beh_refl (x : S) : Beh m x x := by
  refine ⟨Eq,⟨fun _ _ h => congrArg _ h,fun _ _ h => congrArg (fun z => (m.candidates z).length) h,?_⟩,rfl⟩
  rintro a _ rfl i
  cases atPos m a i <;> simp [MatchStep]

theorem beh_symm {x y : S} (h : Beh m x y) : Beh m y x := by
  obtain ⟨R,r,h⟩ := h
  refine ⟨fun a b => R b a,⟨fun _ _ e => (r.done _ _ e).symm,
    fun _ _ e => (r.len _ _ e).symm,?_⟩,h⟩
  intro a b e i
  have st := r.step b a e i
  cases ea : atPos m a i <;> cases eb : atPos m b i <;> simp [ea,eb,MatchStep] at st ⊢ <;> exact st

theorem beh_trans {x y z : S} (h : Beh m x y) (k : Beh m y z) : Beh m x z := by
  obtain ⟨R,r,h⟩ := h
  obtain ⟨U,u,k⟩ := k
  refine ⟨fun a c => ∃ b, R a b ∧ U b c,⟨?_,?_,?_⟩,y,h,k⟩
  · rintro a c ⟨b,p,q⟩
    exact (r.done a b p).trans (u.done b c q)
  · rintro a c ⟨b,p,q⟩
    exact (r.len a b p).trans (u.len b c q)
  · rintro a c ⟨b,p,q⟩ i
    have f := r.step a b p i
    have g := u.step b c q i
    cases ea : atPos m a i <;> cases eb : atPos m b i <;> cases ec : atPos m c i <;>
      simp [ea,eb,ec,MatchStep] at f g ⊢ <;> exact ⟨_,f,g⟩

def SoundKey (key : S → K) := ∀ x y, key x = key y → Beh m x y

theorem finer {L : Type} (fine : S → L) (sound : SoundKey m m.key)
    (refines : ∀ x y, fine x = fine y → m.key x = m.key y) :
    ∀ x y, fine x = fine y → Beh m x y :=
  fun x y e => sound x y (refines x y e)

def classOf (k : K) (y : S) := ∃ x, m.key x = k ∧ Beh m x y

theorem same_class (sound : SoundKey m m.key) (x y : S) :
    classOf m (m.key x) = classOf m (m.key y) ↔ Beh m x y := by
  constructor
  · intro eq
    have hy : classOf m (m.key y) y := ⟨y,rfl,beh_refl m y⟩
    rw [← eq] at hy
    obtain ⟨a,e,ha⟩ := hy
    exact beh_trans m (sound _ _ e.symm) ha
  · intro h
    funext z
    apply propext
    constructor
    · rintro ⟨a,e,ha⟩
      exact ⟨y,rfl,beh_trans m (beh_symm m h) (beh_trans m (sound _ _ e.symm) ha)⟩
    · rintro ⟨a,e,ha⟩
      exact ⟨x,rfl,beh_trans m h (beh_trans m (sound _ _ e.symm) ha)⟩

theorem behavior_transfer (sound : SoundKey m m.key) : Transfer m (classOf m) := by
  constructor
  · intro x y eq
    obtain ⟨_,r,h⟩ := (same_class m sound x y).mp eq
    exact r.done _ _ h
  · rintro x y eq v ⟨t,ht,hv⟩
    obtain ⟨R,r,h⟩ := (same_class m sound x y).mp eq
    obtain ⟨i,hi⟩ := List.mem_iff_getElem?.mp ht
    have st := r.step _ _ h i
    unfold atPos at st
    rw [hi,Option.bind_some,hv] at st
    cases hx : (m.candidates x)[i]? with
    | none => simp [hx,MatchStep] at st
    | some a =>
      cases hw : m.step x a with
      | none => simp [hx,hw,MatchStep] at st
      | some w =>
        simp [hx,hw,MatchStep] at st
        exact .inr ⟨w,⟨a,List.mem_iff_getElem?.mpr ⟨i,hx⟩,hw⟩,
          (same_class m sound w v).mpr ⟨R,r,st⟩⟩

theorem proposition1 [DecidableEq K] (sound : SoundKey m m.key)
    (s : S) (b : Budget) (r : Result S T) (win : search m .full b s = some r) :
    Certified m s b r ∧ Guarantee m s b r .sibling ∧ Guarantee m s b r .global :=
  conclusion m (classOf m) (behavior_transfer m sound) s b r win

#print axioms theorem2
#print axioms proposition1
#print axioms finer
end FirstProof

namespace FirstProof
variable {S T K B : Type} (m : Model S T K) [DecidableEq K]

-- Any subset of the three resource limits may be left unspecified.
theorem weak_limits (π : K → B) (law : Weak.Transfer m π)
    (s : S) (lim : Limits) (r : Result S T) (win : Finds m .full s lim r) :
    ∃ a g, Finds m .sibling s lim a ∧ Finds m .global s lim g ∧
      Preserves a r ∧ Preserves g r := by
  obtain ⟨b,hb,hw⟩ := win
  obtain ⟨a,ha,pa⟩ := Weak.initial m π law .sibling b s hw
  obtain ⟨g,hg,pg⟩ := Weak.initial m π law .global b s hw
  exact ⟨a,g,⟨b,hb,ha⟩,⟨b,hb,hg⟩,pa,pg⟩

theorem theorem2_limits
    (done : ∀ x y, m.key x = m.key y → m.complete x = m.complete y)
    (order : ∀ x y, m.key x = m.key y → m.candidates x = m.candidates y)
    (safe : IdleSafe m) (s : S) (lim : Limits) (r : Result S T)
    (win : Finds m .full s lim r) :
    ∃ a g, Finds m .sibling s lim a ∧ Finds m .global s lim g ∧
      Preserves a r ∧ Preserves g r :=
  weak_limits m id (idle_transfer m done order safe) s lim r win

theorem proposition1_limits (sound : SoundKey m m.key)
    (s : S) (lim : Limits) (r : Result S T) (win : Finds m .full s lim r) :
    ∃ a g, Finds m .sibling s lim a ∧ Finds m .global s lim g ∧
      Preserves a r ∧ Preserves g r :=
  weak_limits m (classOf m) (behavior_transfer m sound) s lim r win

#print axioms theorem2_limits
#print axioms proposition1_limits
end FirstProof
