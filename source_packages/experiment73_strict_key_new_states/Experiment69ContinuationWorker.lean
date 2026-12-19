
import Lean
import Lake

open Lean Elab System
set_option maxHeartbeats 2000000

instance : ToJson String.Pos.Raw where
  toJson n := toJson n.1

namespace Exp65Strict

namespace TextState

private def newlineIfNeeded (s : String) : String := if s.isEmpty then s else s ++ "\n"

private def renderGoal (goal : MVarId) : MetaM String := do
  let mctx ← getMCtx
  match mctx.findDecl? goal with
  | none => return "unknown goal"
  | some md =>
    let indent := 2
    let clean := md.lctx.sanitizeNames.run' { options := (← getOptions) }
    Meta.withLCtx clean md.localInstances do
      let rec flush (names : List Name) (ty? : Option Expr) (out : String) : MetaM String := do
        if names.isEmpty then return out
        let out := newlineIfNeeded out
        match ty? with
        | none => return out
        | some ty =>
          let fmt ← Meta.ppExpr ty
          return (out ++ (Format.joinSep names.reverse (format " ") ++ " :" ++
            Format.nest indent (Format.line ++ fmt)).group).pretty
      let rec addDecl (names : List Name) (previous? : Option Expr) (out : String)
          (decl : LocalDecl) : MetaM (List Name × Option Expr × String) := do
        match decl with
        | .cdecl _ _ user ty _ _ =>
          let user := user.simpMacroScopes
          let ty ← instantiateMVars ty
          if previous? == none || previous? == some ty then
            return (user :: names, some ty, out)
          let out ← flush names previous? out
          return ([user], some ty, out)
        | .ldecl _ _ user ty val _ _ =>
          let user := user.simpMacroScopes
          let out ← flush names previous? out
          let out := newlineIfNeeded out
          let tyFmt ← Meta.ppExpr (← instantiateMVars ty)
          let valFmt ← Meta.ppExpr (← instantiateMVars val)
          return ([], none, out ++ (format user ++ " : " ++ tyFmt ++ " :=" ++
            Format.nest indent (Format.line ++ valFmt)).group.pretty)
      let (names, ty?, out) ← clean.foldlM (init := ([], none, "")) fun acc decl =>
        if decl.isAuxDecl || decl.isImplementationDetail then pure acc
        else addDecl acc.1 acc.2.1 acc.2.2 decl
      let out ← flush names ty? out
      let target ← Meta.ppExpr (← instantiateMVars md.type)
      let rendered := out ++ "\n" ++ (Meta.getGoalPrefix md ++ Format.nest indent target).pretty
      match md.userName with
      | Name.anonymous => return rendered
      | n => return "case " ++ n.eraseMacroScopes.toString ++ "\n" ++ rendered

def renderM (goals : List MVarId) : MetaM String := do
  if goals.isEmpty then return "no goals"
  return (String.intercalate "\n\n" (← goals.mapM renderGoal)).trimAscii.toString

def render (ctx : ContextInfo) (goals : List MVarId) : IO String :=
  if goals.isEmpty then pure "no goals" else ctx.runMetaM {} (renderM goals)

end TextState

namespace Structural

structure Renaming where
  emvars : List MVarId := []
  lmvars : List LMVarId := []
  lparams : List Name := []
  externalFVars : List FVarId := []
deriving Inhabited

abbrev EncodeM := StateT Renaming MetaM

private def indexOf? [BEq α] (needle : α) : List α → Option Nat
  | [] => none
  | x :: xs => if x == needle then some 0 else (indexOf? needle xs).map Nat.succ

private def sexp (tag : String) (parts : List String) : String :=
  "(" ++ tag ++ (if parts.isEmpty then "" else " " ++ String.intercalate " " parts) ++ ")"

private def q (s : String) : String := reprStr s

private def binder : BinderInfo → String
  | .default => "explicit"
  | .implicit => "implicit"
  | .strictImplicit => "strictImplicit"
  | .instImplicit => "instImplicit"

private def localKind : LocalDeclKind → String
  | .default => "default"
  | .implDetail => "implDetail"
  | .auxDecl => "auxDecl"

private def metaKind : MetavarKind → String
  | .natural => "natural"
  | .synthetic => "synthetic"
  | .syntheticOpaque => "syntheticOpaque"

private def levelMVarNumber (id : LMVarId) : EncodeM Nat := do
  let s ← get
  match indexOf? id s.lmvars with
  | some i => pure i
  | none =>
    let i := s.lmvars.length
    set { s with lmvars := s.lmvars ++ [id] }
    pure i

private def levelParamNumber (id : Name) : EncodeM Nat := do
  let s ← get
  match indexOf? id s.lparams with
  | some i => pure i
  | none =>
    let i := s.lparams.length
    set { s with lparams := s.lparams ++ [id] }
    pure i

private partial def encodeLevel : Level → EncodeM String
  | .zero => pure "L0"
  | .succ x => return sexp "LS" [← encodeLevel x]
  | .max x y => return sexp "LMAX" [← encodeLevel x, ← encodeLevel y]
  | .imax x y => return sexp "LIMAX" [← encodeLevel x, ← encodeLevel y]
  | .param n => return sexp "LP" [toString (← levelParamNumber n)]
  | .mvar id => do
    let assigned? ← getLevelMVarAssignment? id
    match assigned? with
    | some value => encodeLevel value
    | none => return sexp "LM" [toString (← levelMVarNumber id)]

private def encodeFVar (locals : List FVarId) (id : FVarId) : EncodeM String := do
  match indexOf? id locals with
  | some i => return "L" ++ toString i
  | none =>
    let s ← get
    match indexOf? id s.externalFVars with
    | some i => return "X" ++ toString i
    | none =>
      let i := s.externalFVars.length
      set { s with externalFVars := s.externalFVars ++ [id] }
      return "X" ++ toString i

private partial def encodeExpr (locals : List FVarId) (e : Expr) : EncodeM String := do
  match e with
  | .bvar i => return sexp "B" [toString i]
  | .fvar id => return sexp "F" [← encodeFVar locals id]
  | .mvar id =>
    let assigned? ← getExprMVarAssignment? id
    match assigned? with
    | some value => encodeExpr locals value
    | none =>
      let s ← get
      match indexOf? id s.emvars with
      | some i => return sexp "MREF" [toString i]
      | none =>
        let i := s.emvars.length
        set { s with emvars := s.emvars ++ [id] }
        let mctx ← getMCtx
        match mctx.findDecl? id with
        | none => return sexp "M" [toString i, "missing"]
        | some md =>
          let allowed ← md.lctx.getFVarIds.toList.mapM (encodeFVar locals)
          let instances ← md.localInstances.toList.mapM fun inst => do
            return sexp "INSTANCE" [q inst.className.toString, ← encodeExpr locals inst.fvar]
          let ty ← encodeExpr locals md.type
          return sexp "M" [toString i, metaKind md.kind, toString md.lctx.size,
            toString md.numScopeArgs, sexp "MCTX" allowed, sexp "MINST" instances, ty]
  | .sort u => return sexp "SORT" [← encodeLevel u]
  | .const n us => return sexp "CONST" [q n.toString, sexp "LEVELS" (← us.mapM encodeLevel)]
  | .app f a => return sexp "APP" [← encodeExpr locals f, ← encodeExpr locals a]
  | .lam _ ty body bi => return sexp "LAM" [binder bi, ← encodeExpr locals ty, ← encodeExpr locals body]
  | .forallE _ ty body bi => return sexp "FORALL" [binder bi, ← encodeExpr locals ty, ← encodeExpr locals body]
  | .letE _ ty value body nondep => return sexp "LET" [toString nondep,
      ← encodeExpr locals ty, ← encodeExpr locals value, ← encodeExpr locals body]
  | .lit lit => return sexp "LIT" [q (reprStr lit)]
  | .mdata _ body => encodeExpr locals body
  | .proj n i body => return sexp "PROJ" [q n.toString, toString i, ← encodeExpr locals body]

private def registered (md : MetavarDecl) (id : FVarId) : Bool :=
  md.localInstances.any fun inst =>
    match inst.fvar with
    | .fvar other => other == id
    | _ => false

private def encodeLocal (md : MetavarDecl) (locals : List FVarId)
    (decl : LocalDecl) : EncodeM String := do
  match decl with
  | .cdecl _ id _ ty bi kind =>
    return sexp "LOCAL" ["cdecl", ← encodeFVar locals id, binder bi, localKind kind,
      toString (registered md id), ← encodeExpr locals ty]
  | .ldecl _ id _ ty value nondep kind =>
    return sexp "LOCAL" ["ldecl", ← encodeFVar locals id, localKind kind,
      toString nondep, toString (registered md id), ← encodeExpr locals ty,
      ← encodeExpr locals value]

private def encodeGoal (id : MVarId) : EncodeM String := do
  let mctx ← getMCtx
  match mctx.findDecl? id with
  | none => return sexp "GOAL" ["missing"]
  | some md =>
    let locals := md.lctx.getFVarIds.toList
    let declarations ← md.lctx.foldlM (init := ([] : List String)) fun out decl => do
      return out ++ [← encodeLocal md locals decl]
    let instances ← md.localInstances.toList.mapM fun inst => do
      return sexp "INSTANCE" [q inst.className.toString, ← encodeExpr locals inst.fvar]
    let target ← encodeExpr locals md.type
    return sexp "GOAL" [metaKind md.kind, toString md.numScopeArgs,
      sexp "INSTANCES" instances, sexp "LOCALS" declarations, sexp "TARGET" [target]]

def encodeM (goals : List MVarId) : MetaM String := do
  let action : EncodeM (List String) := goals.mapM encodeGoal
  let result ← action.run {}
  return sexp "STATE" [sexp "GOALS" result.1]

def encode (ctx : ContextInfo) (goals : List MVarId) : IO String :=
  ctx.runMetaM {} (encodeM goals)

end Structural

structure Branch where
  tactic : String
  executable : Bool
  preText : String
  preStruct : String
  afterText : Option String := none
  afterStruct : Option String := none
  goalCount : Option Nat := none
  error : Option String := none
deriving ToJson

structure Result where
  targetFound : Bool
  pos : Nat
  endPos : Nat
  preGoalCount : Option Nat := none
  beforeText : Option String := none
  beforeStruct : Option String := none
  originalAfterText : Option String := none
  originalAfterStruct : Option String := none
  originalGoalCount : Option Nat := none
  authored : Option Branch := none
  candidates : Array Branch := #[]
deriving ToJson

def runSyntax (ctx : ContextInfo) (ti : TacticInfo) (label : String) (stx : Syntax) : IO Branch := do
  let beforeCtx := { ctx with mctx := ti.mctxBefore }
  let preText ← TextState.render beforeCtx ti.goalsBefore
  let preStruct ← Structural.encode beforeCtx ti.goalsBefore
  try
    let value ← beforeCtx.runMetaM {} do
      let [goal] := ti.goalsBefore | throwError "Exp51 requires one pre-state goal"
      let action : Term.TermElabM (List MVarId) := Tactic.run goal (Tactic.evalTactic stx)
      let (after, _) ← liftM (m := MetaM) <|
        Term.TermElabM.run action ({} : Term.Context) ({} : Term.State)
      let text ← TextState.renderM after
      let structural ← Structural.encodeM after
      pure (text, structural, after.length)
    return {
      tactic := label
      executable := true
      preText := preText
      preStruct := preStruct
      afterText := some value.1
      afterStruct := some value.2.1
      goalCount := some value.2.2
    }
  catch ex =>
    return {
      tactic := label
      executable := false
      preText := preText
      preStruct := preStruct
      error := some (toString ex)
    }

def runText (ctx : ContextInfo) (ti : TacticInfo) (text : String) : IO Branch := do
  match Parser.runParserCategory ctx.env `tactic text with
  | .ok stx => runSyntax ctx ti text stx
  | .error err =>
    let beforeCtx := { ctx with mctx := ti.mctxBefore }
    return {
      tactic := text
      executable := false
      preText := (← TextState.render beforeCtx ti.goalsBefore)
      preStruct := (← Structural.encode beforeCtx ti.goalsBefore)
      error := some ("parse: " ++ err)
    }

private partial def runTexts (ctx : ContextInfo) (ti : TacticInfo)
    (texts : List String) (out : Array Branch) : IO (Array Branch) := do
  match texts with
  | [] => pure out
  | text :: rest => runTexts ctx ti rest (out.push (← runText ctx ti text))

/-! ## Exp65 additions

Everything above this point is copied from the Exp51 live worker with only the
namespace renamed, so the lenient branches reproduce the archived measurement.
Everything below adds the strict execution path. -/

structure MessageRecord where
  severity : String
  text : String
  bytes : Nat
deriving ToJson

structure StrictBranch where
  tactic : String
  runMode : String
  envMode : String
  parseOk : Bool
  threw : Bool
  error : Option String := none
  preText : String
  preStruct : String
  afterText : Option String := none
  afterStruct : Option String := none
  goalCount : Option Nat := none
  messages : Array MessageRecord := #[]
  errorMessages : Nat := 0
  warningMessages : Nat := 0
  proofHasSorry : Option Bool := none
  proofHasSyntheticSorry : Option Bool := none
  selfReference : Option Bool := none
  recursiveSelfUse : Option Bool := none
  newConstants : Array String := #[]
  danglingMVars : Option Nat := none
  proofHasLevelMVars : Option Bool := none
  kernelChecked : Bool := false
  kernelOk : Option Bool := none
  kernelError : Option String := none
deriving ToJson

structure RootPosition where
  parentKind : String
  firstInSequence : Bool
  goalIsBlockStart : Bool
  blockIsFirstInCommand : Bool
  theoremStart : Bool
deriving ToJson

structure StrictResult where
  targetFound : Bool
  pos : Nat
  endPos : Nat
  declName : String
  position : Option RootPosition := none
  parentDecl : Option String := none
  commandIndex : Option Nat := none
  maxHeartbeats : Option Nat := none
  envBeforeAvailable : Option Bool := none
  envBeforeMissing : Array String := #[]
  declInEnvBefore : Option Bool := none
  declInCommandEnv : Option Bool := none
  preGoalCount : Option Nat := none
  beforeText : Option String := none
  beforeStruct : Option String := none
  originalAfterText : Option String := none
  originalAfterStruct : Option String := none
  originalGoalCount : Option Nat := none
  authored : Option Branch := none
  candidates : Array Branch := #[]
  auditAuthored : Option StrictBranch := none
  auditCandidates : Array StrictBranch := #[]
  strictAuthored : Option StrictBranch := none
  strictCandidates : Array StrictBranch := #[]
deriving ToJson

structure Request where
  /-- `measure` executes the root; `header` only imports the file's header. -/
  mode : String := "measure"
  source : String
  targetPos : Nat := 0
  targetEndPos : Nat := 0
  output : String
  declName : String := ""
  candidates : Array String := #[]
deriving FromJson

structure HeaderResult where
  headerOk : Bool
  messages : Array String
deriving ToJson

private def clip (s : String) (n : Nat) : String :=
  String.ofList (s.toList.take n)

private def severityName : MessageSeverity → String
  | .information => "information"
  | .warning => "warning"
  | .error => "error"

private def addConstants (out : NameSet) (e : Expr) : NameSet :=
  e.getUsedConstants.foldl (fun acc n => acc.insert n) out

/-- Constants that the recovered pre-state mentions. -/
def preStateConstants (ctx : ContextInfo) (ti : TacticInfo) : IO NameSet :=
  ({ ctx with mctx := ti.mctxBefore } : ContextInfo).runMetaM {} do
    let mut out : NameSet := {}
    for goal in ti.goalsBefore do
      match (← getMCtx).findDecl? goal with
      | none => pure ()
      | some md =>
        out := addConstants out (← instantiateMVars md.type)
        for decl in md.lctx do
          out := addConstants out (← instantiateMVars decl.type)
          match decl.value? with
          | some value => out := addConstants out (← instantiateMVars value)
          | none => pure ()
    return out

/-- Re-check a closing proof with the kernel, as a declaration over the goal's local context.

Correction fix1 (the measurement program of Exp65 to Exp67, version 2). Version 1 handed the
kernel the abstracted term as it was and declared it a theorem. That rejected three kinds of
valid proofs: a local context whose declarations still mention assigned metavariables (for
example a `let`), a local context or goal with universe metavariables (for example
`α : Type ?u` of an auto-bound implicit in a theorem header), and a goal that is data (for
example a `Decidable` instance). Version 2 instantiates the assigned metavariables, turns the
universe metavariables of the declaration's type into universe parameters, as the elaborator
does when it adds a declaration, and checks a data goal as an opaque definition. Expression
metavariables in the proof or the goal, and universe metavariables that occur only in the
proof, are still rejected with the messages of version 1. -/
private def kernelCheck (goal : MVarId) (proof : Expr) : MetaM (Bool × Option Bool × Option String) := do
  if proof.hasExprMVar then
    return (false, none, some "proof term has metavariables")
  goal.withContext do
    let goalType ← instantiateMVars (← goal.getType)
    if goalType.hasExprMVar then
      return (false, none, some "goal type has metavariables")
    let fvars := (← getLCtx).getFVars
    let value₀ ← instantiateMVars (← Meta.mkLambdaFVars fvars proof)
    let type₀ ← instantiateMVars (← Meta.mkForallFVars fvars goalType)
    let used := (collectLevelParams (collectLevelParams {} type₀) value₀).params
    -- Universe metavariables of the type become parameters u_exp65_1, u_exp65_2, ...; the proof
    -- takes the same parameters. The metavariable context itself is not changed.
    let r₁ := (← getMCtx).levelMVarToParam (fun n => used.contains n) (fun _ => false) type₀ `u_exp65
    let r₂ := r₁.mctx.levelMVarToParam (fun n => used.contains n || r₁.newParamNames.contains n)
      (fun m => !r₁.mctx.lAssignment.contains m) value₀ `u_exp65 r₁.nextParamIdx
    let type := r₁.expr
    let value := r₂.expr
    if value.hasLevelMVar && !value₀.hasExprMVar then
      return (false, none, some "proof term has metavariables")
    let params := (collectLevelParams (collectLevelParams {} type) value).params
    let isTheorem ← try Meta.isProp type catch _ => pure true
    let decl := if isTheorem then
        Declaration.thmDecl {
          name := `_exp65_kernel_check
          levelParams := params.toList
          type := type
          value := value
        }
      else
        Declaration.defnDecl {
          name := `_exp65_kernel_check
          levelParams := params.toList
          type := type
          value := value
          hints := .opaque
          safety := .safe
        }
    try
      addDecl decl
      return (true, some true, none)
    catch ex =>
      return (true, some false, some (clip (← ex.toMessageData.toString) 2000))

/-- Proof-term occurrences of the declaration's own recursive placeholder. -/
private def usesAuxDecl (goal : MVarId) (proof : Expr) : MetaM Bool :=
  goal.withContext do
    let lctx ← getLCtx
    return proof.hasAnyFVar fun fvarId =>
      match lctx.find? fvarId with
      | some decl => decl.isAuxDecl
      | none => false

/-- Execute one branch with messages captured and the proof term inspected.
`runMode` is `lenient_audit` (the Exp51 options, error recovery on) or `strict`
(error recovery off, elaboration errors not turned into `sorry`). The function
never throws; failures become fields. -/
def runInspected (runMode : String) (ctx : ContextInfo) (env : Environment) (envMode : String)
    (envBefore : Environment) (declNames : List Name) (preConsts : NameSet)
    (ti : TacticInfo) (label : String) (stx? : Except String Syntax) : IO StrictBranch := do
  let strict := runMode == "strict"
  let strictCtx : ContextInfo := { ctx with env := env, mctx := ti.mctxBefore }
  let preText ← TextState.render strictCtx ti.goalsBefore
  let preStruct ← Structural.encode strictCtx ti.goalsBefore
  let base : StrictBranch := {
    tactic := label, runMode := runMode, envMode := envMode, parseOk := true, threw := false,
    preText := preText, preStruct := preStruct }
  match stx? with
  | .error err => return { base with parseOk := false, threw := true, error := some ("parse: " ++ err) }
  | .ok stx =>
    try
      strictCtx.runMetaM {} do
        let [goal] := ti.goalsBefore | throwError "Exp65 requires one pre-state goal"
        modifyThe Core.State fun s => { s with messages := {} }
        let outcome : Except String (List MVarId) ← tryCatchRuntimeEx
          (do
            let action : Term.TermElabM (List MVarId) :=
              if strict then
                Term.withoutErrToSorry <| Tactic.run goal (Tactic.withoutRecover (Tactic.evalTactic stx))
              else
                Tactic.run goal (Tactic.evalTactic stx)
            let (after, _) ← liftM (m := MetaM) <|
              Term.TermElabM.run action ({} : Term.Context) ({} : Term.State)
            pure (Except.ok after))
          (fun ex => do return Except.error (clip (← ex.toMessageData.toString) 4000))
        let log := (← getThe Core.State).messages.toArray
        let mut records : Array MessageRecord := #[]
        let mut errors := 0
        let mut warnings := 0
        for msg in log do
          let text ← msg.data.toString
          records := records.push {
            severity := severityName msg.severity, text := clip text 500, bytes := text.utf8ByteSize }
          match msg.severity with
          | .error => errors := errors + 1
          | .warning => warnings := warnings + 1
          | .information => pure ()
        let withMessages := { base with messages := records, errorMessages := errors, warningMessages := warnings }
        match outcome with
        | .error err => return { withMessages with threw := true, error := some err }
        | .ok after =>
          let text ← TextState.renderM after
          let structural ← Structural.encodeM after
          let proof ← instantiateMVars (mkMVar goal)
          let used := proof.getUsedConstants
          let selfRef := used.any fun n => declNames.contains n
          let recursive ← usesAuxDecl goal proof
          let fresh := used.filter fun n => !envBefore.contains n && !preConsts.contains n
          let unassigned ← Meta.getMVars proof
          let dangling := unassigned.filter fun m => !after.contains m
          let (checked, kernelOk, kernelError) ←
            if after.isEmpty then kernelCheck goal proof else pure (false, none, none)
          return { withMessages with
            afterText := some text
            afterStruct := some structural
            goalCount := some after.length
            proofHasSorry := some proof.hasSorry
            proofHasSyntheticSorry := some proof.hasSyntheticSorry
            selfReference := some selfRef
            recursiveSelfUse := some recursive
            newConstants := (fresh.map toString).extract 0 20
            danglingMVars := if after.isEmpty then some dangling.size else none
            proofHasLevelMVars := some proof.hasLevelMVar
            kernelChecked := checked
            kernelOk := kernelOk
            kernelError := kernelError }
    catch ex =>
      return { base with threw := true, error := some ("worker: " ++ clip (toString ex) 4000) }

structure Target where
  ctx : ContextInfo
  ti : TacticInfo
  commandIndex : Nat
  envBefore : Environment
  position : RootPosition

structure FindState where
  found : Array Target := #[]
  /-- Goal of the first outermost tactic block met in the current command. -/
  firstBlockGoal? : Option MVarId := none

abbrev FindM := StateT FindState IO

/-- Position of the first tactic inside a tactic sequence node. -/
private def firstTacticPos? (seq : Syntax) : Option Nat := Id.run do
  for arg in seq.getArgs do
    if arg.isAtom then continue
    if arg.isOfKind nullKind then
      for item in arg.getArgs do
        if !item.isAtom then return (item.getPos? true).map (·.1)
      return none
    return (arg.getPos? true).map (·.1)
  return none

private def considerTactic (ctx : ContextInfo) (ti : TacticInfo) (parent : InfoTree)
    (outer? : Option TacticInfo) (targetPos targetEnd commandIndex : Nat)
    (envBefore : Environment) : FindM Unit := do
  match parent with
  | .node (Info.ofTacticInfo parentTi) _ =>
    match parentTi.stx.getKind with
    | ``Lean.Parser.Tactic.tacticSeq1Indented
    | ``Lean.Parser.Tactic.tacticSeqBracketed
    | ``Lean.Parser.Tactic.rewriteSeq =>
      let some start := ti.stx.getPos? true | pure ()
      let some finish := ti.stx.getTailPos? true | pure ()
      if start.1 != targetPos || finish.1 != targetEnd then pure ()
      else
        let firstInSequence := firstTacticPos? parentTi.stx == some start.1
        let blockGoal? := outer?.bind fun o => o.goalsBefore.head?
        let goalIsBlockStart := blockGoal?.isSome && blockGoal? == ti.goalsBefore.head?
        let blockIsFirst := blockGoal?.isSome && blockGoal? == (← get).firstBlockGoal?
        let position : RootPosition := {
          parentKind := toString parentTi.stx.getKind
          firstInSequence := firstInSequence
          goalIsBlockStart := goalIsBlockStart
          blockIsFirstInCommand := blockIsFirst
          theoremStart := firstInSequence && goalIsBlockStart && blockIsFirst
        }
        modify fun s => { s with found := s.found.push { ctx, ti, commandIndex, envBefore, position } }
    | _ => pure ()
  | _ => pure ()

mutual
  private partial def find (ctx : ContextInfo) (tree parent : InfoTree) (outer? : Option TacticInfo)
      (start finish commandIndex : Nat) (envBefore : Environment) : FindM Unit := do
    match tree with
    | .context inner child =>
      match inner.mergeIntoOuter? ctx with
      | some merged => find merged child tree outer? start finish commandIndex envBefore
      | none => throw <| IO.userError "Exp65 ContextInfo merge failed"
    | .node info children =>
      let mut outer? := outer?
      match info with
      | .ofTacticInfo ti =>
        if outer?.isNone then
          outer? := some ti
          if (← get).firstBlockGoal?.isNone then
            modify fun s => { s with firstBlockGoal? := ti.goalsBefore.head? }
        considerTactic ctx ti parent outer? start finish commandIndex envBefore
      | _ => pure ()
      findChildren ctx children.toList tree outer? start finish commandIndex envBefore
    | _ => pure ()

  private partial def findChildren (ctx : ContextInfo) (children : List InfoTree)
      (parent : InfoTree) (outer? : Option TacticInfo) (start finish commandIndex : Nat)
      (envBefore : Environment) : FindM Unit := do
    match children with
    | [] => pure ()
    | child :: rest =>
      find ctx child parent outer? start finish commandIndex envBefore
      findChildren ctx rest parent outer? start finish commandIndex envBefore
end

private def findTop (tree : InfoTree) (start finish commandIndex : Nat)
    (envBefore : Environment) : FindM Unit := do
  match tree with
  | .context ctx child =>
    match ctx.mergeIntoOuter? none with
    | some merged => find merged child tree none start finish commandIndex envBefore
    | none => throw <| IO.userError "Exp65 top-level ContextInfo merge failed"
  | _ => pure ()

/-- Follow the command snapshots exactly as `IO.processCommandsIncrementally`
does, keeping the command state before each command. -/
private partial def collectSnapshots (task : Task Language.Lean.CommandParsedSnapshot)
    (out : Array Language.Lean.CommandParsedSnapshot) : Array Language.Lean.CommandParsedSnapshot :=
  let snap := task.get
  let out := out.push snap
  match snap.nextCmdSnap? with
  | some next => collectSnapshots next.task out
  | none => out

private def measure (target : Target) (req : Request) : IO StrictResult := do
  let ctx := target.ctx
  let ti := target.ti
  let declName := req.declName.toName
  let beforeCtx := { ctx with mctx := ti.mctxBefore }
  let afterCtx := { ctx with mctx := ti.mctxAfter }
  let beforeText ← TextState.render beforeCtx ti.goalsBefore
  let beforeStruct ← Structural.encode beforeCtx ti.goalsBefore
  let afterText ← TextState.render afterCtx ti.goalsAfter
  let afterStruct ← Structural.encode afterCtx ti.goalsAfter
  -- Lenient path, identical to Exp51: authored first, then candidates in frozen order.
  let authored ← runSyntax ctx ti "<authored>" ti.stx
  let candidates ← runTexts ctx ti req.candidates.toList #[]
  -- Strict path, run after every lenient branch has finished.
  let preConsts ← preStateConstants ctx ti
  let missing := preConsts.toList.filter fun n => !target.envBefore.contains n
  let available := missing.isEmpty
  let env := if available then target.envBefore else ctx.env
  let envMode := if available then "env_before" else "command_env_fallback"
  let declNames := match ctx.parentDecl? with
    | some parent => if parent == declName then [declName] else [declName, parent]
    | none => [declName]
  let heartbeats ← ctx.runCoreM do return (← read).maxHeartbeats
  -- Audit path: the lenient options again, now with messages and proof terms recorded.
  let auditAuthored ← runInspected "lenient_audit" ctx ctx.env "command_env" target.envBefore
    declNames preConsts ti "<authored>" (.ok ti.stx)
  let mut auditCandidates := #[]
  for text in req.candidates do
    let stx? := Parser.runParserCategory ctx.env `tactic text
    auditCandidates := auditCandidates.push
      (← runInspected "lenient_audit" ctx ctx.env "command_env" target.envBefore
        declNames preConsts ti text stx?)
  -- Strict path.
  let strictAuthored ← runInspected "strict" ctx env envMode target.envBefore declNames preConsts ti
    "<authored>" (.ok ti.stx)
  let mut strictCandidates := #[]
  for text in req.candidates do
    let stx? := Parser.runParserCategory env `tactic text
    strictCandidates := strictCandidates.push
      (← runInspected "strict" ctx env envMode target.envBefore declNames preConsts ti text stx?)
  return {
    targetFound := true
    pos := req.targetPos
    endPos := req.targetEndPos
    declName := req.declName
    position := some target.position
    parentDecl := ctx.parentDecl?.map toString
    commandIndex := some target.commandIndex
    maxHeartbeats := some heartbeats
    envBeforeAvailable := some available
    envBeforeMissing := ((missing.map toString).toArray).extract 0 20
    declInEnvBefore := some (declNames.any fun n => target.envBefore.contains n)
    declInCommandEnv := some (declNames.any fun n => ctx.env.contains n)
    preGoalCount := some ti.goalsBefore.length
    beforeText := some beforeText
    beforeStruct := some beforeStruct
    originalAfterText := some afterText
    originalAfterStruct := some afterStruct
    originalGoalCount := some ti.goalsAfter.length
    authored := some authored
    candidates := candidates
    auditAuthored := some auditAuthored
    auditCandidates := auditCandidates
    strictAuthored := some strictAuthored
    strictCandidates := strictCandidates
  }

unsafe def checkHeader (req : Request) : IO Unit := do
  let source : FilePath := ⟨req.source⟩
  let input ← IO.FS.readFile source
  enableInitializersExecution
  let inputCtx := Parser.mkInputContext input source.toString
  let (header, _, messages) ← Parser.parseHeader inputCtx
  let (_, messages) ← processHeader header {} messages inputCtx
  let texts ← messages.toList.toArray.mapM fun m => m.toString
  let output : FilePath := ⟨req.output⟩
  if let some parent := output.parent then IO.FS.createDirAll parent
  IO.FS.writeFile output (toJson ({ headerOk := !messages.hasErrors, messages := texts } : HeaderResult)).pretty

unsafe def elaborate (req : Request) : IO Unit := do
  let source : FilePath := ⟨req.source⟩
  let output : FilePath := ⟨req.output⟩
  let input ← IO.FS.readFile source
  enableInitializersExecution
  let inputCtx := Parser.mkInputContext input source.toString
  let (header, parserState, messages) ← Parser.parseHeader inputCtx
  let (env, messages) ← processHeader header {} messages inputCtx
  if messages.hasErrors then throw <| IO.userError "Exp65 source header failed"
  let env := env.setMainModule (← moduleNameOfFileName source none)
  let commandState := { Command.mkState env messages {} with infoState.enabled := true }
  let first ← Language.Lean.processCommands inputCtx parserState commandState none
  let snaps := collectSnapshots first #[]
  let mut previousEnv := commandState.env
  let mut found : Array Target := #[]
  for h : index in [0:snaps.size] do
    let snap := snaps[index]
    if let some tree := snap.elabSnap.infoTreeSnap.get.infoTree? then
      let (_, out) ← (findTop tree req.targetPos req.targetEndPos index previousEnv).run { found }
      found := out.found
    previousEnv := snap.elabSnap.resultSnap.get.cmdState.env
  let result : StrictResult ←
    match found.toList with
    | [target] => measure target req
    | [] => pure { targetFound := false, pos := req.targetPos, endPos := req.targetEndPos,
                   declName := req.declName }
    | rows => throw <| IO.userError s!"Exp65 ambiguous TacticInfo target: {rows.length}"
  if let some parent := output.parent then IO.FS.createDirAll parent
  IO.FS.writeFile output (toJson result).pretty

end Exp65Strict

/-! # Exp69 additions: one-step continuations

Everything above this point is the Exp65 measurement program, version 2, unchanged (its
`measure` and `header` modes are kept). The `continue` mode below finds the root as `measure`
does, executes each requested branch on the root goal under the strict path, and then, from the
state the branch reached, executes every requested continuation tactic on the remaining
goal list, as the next tactic of a proof would. Every continuation starts from the same saved
state (the whole Core and Meta state, fix1) and has its own heartbeat budget.
One JSON line is appended to the output after the root and after every branch, so the lines
written before a timeout survive it. -/

namespace Exp69

open Exp65Strict

/-! The structural record of Exp65 with two changes, the key that the manuscript proposes:
the names of accessible hypotheses are recorded (inaccessible and shadowed ones as `_`), and an
instance-implicit argument of a constant is replaced by the name of its class, which normalizes
instance paths. Everything else is serialized as in `Structural`. -/
namespace Named

abbrev EncodeM := StateT Structural.Renaming MetaM

private def indexOf? [BEq α] (needle : α) : List α → Option Nat
  | [] => none
  | x :: xs => if x == needle then some 0 else (indexOf? needle xs).map Nat.succ

private def sexp (tag : String) (parts : List String) : String :=
  "(" ++ tag ++ (if parts.isEmpty then "" else " " ++ String.intercalate " " parts) ++ ")"

private def q (s : String) : String := reprStr s

private def binder : BinderInfo → String
  | .default => "explicit"
  | .implicit => "implicit"
  | .strictImplicit => "strictImplicit"
  | .instImplicit => "instImplicit"

private def localKind : LocalDeclKind → String
  | .default => "default"
  | .implDetail => "implDetail"
  | .auxDecl => "auxDecl"

private def metaKind : MetavarKind → String
  | .natural => "natural"
  | .synthetic => "synthetic"
  | .syntheticOpaque => "syntheticOpaque"

private def levelMVarNumber (id : LMVarId) : EncodeM Nat := do
  let s ← get
  match indexOf? id s.lmvars with
  | some i => pure i
  | none =>
    let i := s.lmvars.length
    set { s with lmvars := s.lmvars ++ [id] }
    pure i

private def levelParamNumber (id : Name) : EncodeM Nat := do
  let s ← get
  match indexOf? id s.lparams with
  | some i => pure i
  | none =>
    let i := s.lparams.length
    set { s with lparams := s.lparams ++ [id] }
    pure i

private partial def encodeLevel : Level → EncodeM String
  | .zero => pure "L0"
  | .succ x => return sexp "LS" [← encodeLevel x]
  | .max x y => return sexp "LMAX" [← encodeLevel x, ← encodeLevel y]
  | .imax x y => return sexp "LIMAX" [← encodeLevel x, ← encodeLevel y]
  | .param n => return sexp "LP" [toString (← levelParamNumber n)]
  | .mvar id => do
    let assigned? ← getLevelMVarAssignment? id
    match assigned? with
    | some value => encodeLevel value
    | none => return sexp "LM" [toString (← levelMVarNumber id)]

private def encodeFVar (locals : List FVarId) (id : FVarId) : EncodeM String := do
  match indexOf? id locals with
  | some i => return "L" ++ toString i
  | none =>
    let s ← get
    match indexOf? id s.externalFVars with
    | some i => return "X" ++ toString i
    | none =>
      let i := s.externalFVars.length
      set { s with externalFVars := s.externalFVars ++ [id] }
      return "X" ++ toString i

/-- For each of the first `n` arguments of constant `c`: the class name if the parameter is
instance-implicit. Read from the binders of the constant's type; stops at the first non-binder. -/
private def instanceMask (c : Name) (n : Nat) : MetaM (Array (Option String)) := do
  let some info := (← getEnv).find? c | return #[]
  let mut ty := info.type
  let mut out : Array (Option String) := #[]
  for _ in [0:n] do
    match ty with
    | .forallE _ d b bi =>
      out := out.push (if bi.isInstImplicit then
        some ((d.getAppFn.constName?.map toString).getD "?") else none)
      ty := b
    | _ => break
  return out

private partial def encodeExpr (locals : List FVarId) (e : Expr) : EncodeM String := do
  match e with
  | .bvar i => return sexp "B" [toString i]
  | .fvar id => return sexp "F" [← encodeFVar locals id]
  | .mvar id =>
    let assigned? ← getExprMVarAssignment? id
    match assigned? with
    | some value => encodeExpr locals value
    | none =>
      let s ← get
      match indexOf? id s.emvars with
      | some i => return sexp "MREF" [toString i]
      | none =>
        let i := s.emvars.length
        set { s with emvars := s.emvars ++ [id] }
        let mctx ← getMCtx
        match mctx.findDecl? id with
        | none => return sexp "M" [toString i, "missing"]
        | some md =>
          let allowed ← md.lctx.getFVarIds.toList.mapM (encodeFVar locals)
          let instances ← md.localInstances.toList.mapM fun inst => do
            return sexp "INSTANCE" [q inst.className.toString, ← encodeExpr locals inst.fvar]
          let ty ← encodeExpr locals md.type
          return sexp "M" [toString i, metaKind md.kind, toString md.lctx.size,
            toString md.numScopeArgs, sexp "MCTX" allowed, sexp "MINST" instances, ty]
  | .sort u => return sexp "SORT" [← encodeLevel u]
  | .const n us => return sexp "CONST" [q n.toString, sexp "LEVELS" (← us.mapM encodeLevel)]
  | .app .. =>
    let fn := e.getAppFn
    let args := e.getAppArgs
    let mask ← match fn with
      | .const c _ => liftM (m := MetaM) (instanceMask c args.size)
      | _ => pure #[]
    let mut acc ← encodeExpr locals fn
    for h : i in [0:args.size] do
      let arg ← match mask[i]? with
        | some (some cls) => pure (sexp "INSTARG" [q cls])
        | _ => encodeExpr locals args[i]
      acc := sexp "APP" [acc, arg]
    return acc
  | .lam _ ty body bi => return sexp "LAM" [binder bi, ← encodeExpr locals ty, ← encodeExpr locals body]
  | .forallE _ ty body bi => return sexp "FORALL" [binder bi, ← encodeExpr locals ty, ← encodeExpr locals body]
  | .letE _ ty value body nondep => return sexp "LET" [toString nondep,
      ← encodeExpr locals ty, ← encodeExpr locals value, ← encodeExpr locals body]
  | .lit lit => return sexp "LIT" [q (reprStr lit)]
  | .mdata _ body => encodeExpr locals body
  | .proj n i body => return sexp "PROJ" [q n.toString, toString i, ← encodeExpr locals body]

private def registered (md : MetavarDecl) (id : FVarId) : Bool :=
  md.localInstances.any fun inst =>
    match inst.fvar with
    | .fvar other => other == id
    | _ => false

/-- The name a later tactic can use for this hypothesis, or `_`. -/
private def accessibleName (lctx : LocalContext) (decl : LocalDecl) : String :=
  let n := decl.userName
  if n.isAnonymous || n.hasMacroScopes || n.isInaccessibleUserName then "_"
  else if lctx.getRoundtrippingUserName? decl.fvarId != some n then "_"
  else n.toString

private def encodeLocal (md : MetavarDecl) (locals : List FVarId)
    (decl : LocalDecl) : EncodeM String := do
  let name := q (accessibleName md.lctx decl)
  match decl with
  | .cdecl _ id _ ty bi kind =>
    return sexp "LOCAL" ["cdecl", ← encodeFVar locals id, sexp "NAME" [name], binder bi, localKind kind,
      toString (registered md id), ← encodeExpr locals ty]
  | .ldecl _ id _ ty value nondep kind =>
    return sexp "LOCAL" ["ldecl", ← encodeFVar locals id, sexp "NAME" [name], localKind kind,
      toString nondep, toString (registered md id), ← encodeExpr locals ty,
      ← encodeExpr locals value]

private def encodeGoal (id : MVarId) : EncodeM String := do
  let mctx ← getMCtx
  match mctx.findDecl? id with
  | none => return sexp "GOAL" ["missing"]
  | some md =>
    let locals := md.lctx.getFVarIds.toList
    let declarations ← md.lctx.foldlM (init := ([] : List String)) fun out decl => do
      return out ++ [← encodeLocal md locals decl]
    let instances ← md.localInstances.toList.mapM fun inst => do
      return sexp "INSTANCE" [q inst.className.toString, ← encodeExpr locals inst.fvar]
    let target ← encodeExpr locals md.type
    return sexp "GOAL" [metaKind md.kind, toString md.numScopeArgs,
      sexp "INSTANCES" instances, sexp "LOCALS" declarations, sexp "TARGET" [target]]

def encodeM (goals : List MVarId) : MetaM String := do
  let action : EncodeM (List String) := goals.mapM encodeGoal
  let result ← action.run {}
  return sexp "NAMEDSTATE" [sexp "GOALS" result.1]

end Named

/-- Names of the accessible hypotheses of the first goal, in context order, as a tactic writes them. -/
def accessibleNames (goals : List MVarId) : MetaM (Array String) := do
  let some goal := goals.head? | return #[]
  let some md := (← getMCtx).findDecl? goal | return #[]
  let mut out : Array String := #[]
  for decl in md.lctx do
    if decl.isAuxDecl || decl.isImplementationDetail then continue
    let n := decl.userName
    if n.isAnonymous || n.hasMacroScopes || n.isInaccessibleUserName then continue
    if md.lctx.getRoundtrippingUserName? decl.fvarId != some n then continue
    out := out.push n.toString
  return out

structure StepRecord where
  tactic : String
  parseOk : Bool := true
  threw : Bool := false
  error : Option String := none
  goalCount : Option Nat := none
  afterText : Option String := none
  afterStruct : Option String := none
  afterNamed : Option String := none
  errorMessages : Nat := 0
  warningMessages : Nat := 0
  firstError : Option String := none
  proofHasSorry : Option Bool := none
  selfReference : Option Bool := none
  recursiveSelfUse : Option Bool := none
  kernelChecked : Bool := false
  kernelOk : Option Bool := none
  kernelError : Option String := none
  mainGoalNames : Array String := #[]
deriving ToJson

/-- The strict success rule of Exp65 for one step (the archived rule is not run here). -/
def StepRecord.strictOk (r : StepRecord) : Bool :=
  r.parseOk && !r.threw && r.goalCount.isSome && r.errorMessages == 0 &&
    r.proofHasSorry == some false && r.selfReference == some false && r.recursiveSelfUse == some false &&
    (r.goalCount != some 0 || r.kernelOk == some true)

/-- `Tactic.run` for a list of goals: the tactic sees all of them, the first being the main goal,
as the next tactic of a proof would. For one goal this is `Tactic.run`. -/
def runOnGoals (goals : List MVarId) (x : Tactic.TacticM Unit) : Term.TermElabM (List MVarId) := do
  let some main := goals.head? | throwError "no goals"
  main.withContext do
    let pendingMVarsSaved := (← get).pendingMVars
    modify fun s => { s with pendingMVars := [] }
    let aux : Tactic.TacticM (List MVarId) :=
      try
        x; Tactic.getUnsolvedGoals
      catch ex =>
        if isAbortTacticException ex then Tactic.getUnsolvedGoals else throw ex
    try
      (·.1) <$> (aux { elaborator := .anonymous }).run { goals := goals }
    finally
      modify fun s => { s with pendingMVars := pendingMVarsSaved }

/-- Execute `stx` under the strict path (error recovery off, errors not turned into `sorry`), with
messages captured and its own heartbeat budget. A branch (`goals = [rootGoal]`) runs through
`Tactic.run`, exactly as in `measure`; a continuation runs on all remaining goals through
`runOnGoals`. The proof checks look at the whole proof of the root goal. Never throws. -/
def runSyntaxStep (rootGoal : MVarId) (goals : List MVarId) (declNames : List Name) (label : String)
    (stx : Syntax) (withNames : Bool) : MetaM (StepRecord × Option (List MVarId)) := withCurrHeartbeats do
  let base : StepRecord := { tactic := label }
  let some goal := goals.head? | return ({ base with threw := true, error := some "no goal" }, none)
  let single := goals.length == 1 && goal == rootGoal
  modifyThe Core.State fun s => { s with messages := {} }
  let outcome : Except String (List MVarId) ← tryCatchRuntimeEx
    (do
      let action : Term.TermElabM (List MVarId) :=
        if single then
          Term.withoutErrToSorry <| Tactic.run goal (Tactic.withoutRecover (Tactic.evalTactic stx))
        else
          Term.withoutErrToSorry <| runOnGoals goals (Tactic.withoutRecover (Tactic.evalTactic stx))
      let (after, _) ← liftM (m := MetaM) <|
        Term.TermElabM.run action ({} : Term.Context) ({} : Term.State)
      pure (Except.ok after))
    (fun ex => do return Except.error (clip (← ex.toMessageData.toString) 2000))
  let log := (← getThe Core.State).messages.toArray
  let mut errors := 0
  let mut warnings := 0
  let mut firstError : Option String := none
  for msg in log do
    match msg.severity with
    | .error =>
      errors := errors + 1
      if firstError.isNone then firstError := some (clip (← msg.data.toString) 500)
    | .warning => warnings := warnings + 1
    | .information => pure ()
  let counted := { base with errorMessages := errors, warningMessages := warnings, firstError := firstError }
  match outcome with
  | .error err => return ({ counted with threw := true, error := some err }, none)
  | .ok after =>
    let text ← TextState.renderM after
    let structural ← Structural.encodeM after
    let named ← Named.encodeM after
    let proof ← instantiateMVars (mkMVar rootGoal)
    let selfRef := proof.getUsedConstants.any fun n => declNames.contains n
    let recursive ← usesAuxDecl rootGoal proof
    let (checked, kernelOk, kernelError) ←
      if after.isEmpty then kernelCheck rootGoal proof else pure (false, none, none)
    let names ← if withNames then accessibleNames after else pure #[]
    return ({ counted with
      goalCount := some after.length
      afterText := some text
      afterStruct := some structural
      afterNamed := some named
      proofHasSorry := some proof.hasSorry
      selfReference := some selfRef
      recursiveSelfUse := some recursive
      kernelChecked := checked
      kernelOk := kernelOk
      kernelError := kernelError
      mainGoalNames := names }, some after)

def runTextStep (env : Environment) (rootGoal : MVarId) (goals : List MVarId) (declNames : List Name)
    (text : String) (withNames : Bool) : MetaM (StepRecord × Option (List MVarId)) := do
  match Parser.runParserCategory env `tactic text with
  | .error err => return ({ tactic := text, parseOk := false, threw := true, error := some ("parse: " ++ err) }, none)
  | .ok stx => runSyntaxStep rootGoal goals declNames text stx withNames

structure BranchRequest where
  tactic : String
  continuations : Array String := #[]
deriving FromJson

structure ContinueRequest where
  mode : String
  source : String
  targetPos : Nat
  targetEndPos : Nat
  output : String
  declName : String := ""
  branches : Array BranchRequest := #[]
deriving FromJson

structure RootLine where
  kind : String := "root"
  targetFound : Bool
  pos : Nat
  endPos : Nat
  declName : String
  position : Option RootPosition := none
  envMode : Option String := none
  maxHeartbeats : Option Nat := none
  preGoalCount : Option Nat := none
  beforeText : Option String := none
  beforeStruct : Option String := none
  beforeNamed : Option String := none
  originalAfterText : Option String := none
  originalAfterStruct : Option String := none
  originalGoalCount : Option Nat := none
  authored : Option StepRecord := none
  branches : Nat := 0
deriving ToJson

structure BranchLine where
  kind : String := "branch"
  index : Nat
  branch : StepRecord
  continued : Bool
  continuations : Array StepRecord
deriving ToJson

structure EndLine where
  kind : String := "end"
  branches : Nat
deriving ToJson

private def writeLine [ToJson α] (out : IO.FS.Handle) (value : α) : IO Unit := do
  out.putStrLn (toJson value).compress
  out.flush

def continueTarget (target : Target) (req : ContinueRequest) (out : IO.FS.Handle) : IO Unit := do
  let ctx := target.ctx
  let ti := target.ti
  let declName := req.declName.toName
  -- The environment of the strict path, chosen exactly as in `measure`.
  let preConsts ← preStateConstants ctx ti
  let missing := preConsts.toList.filter fun n => !target.envBefore.contains n
  let available := missing.isEmpty
  let env := if available then target.envBefore else ctx.env
  let envMode := if available then "env_before" else "command_env_fallback"
  let declNames := match ctx.parentDecl? with
    | some parent => if parent == declName then [declName] else [declName, parent]
    | none => [declName]
  let heartbeats ← ctx.runCoreM do return (← read).maxHeartbeats
  let strictCtx : ContextInfo := { ctx with env := env, mctx := ti.mctxBefore }
  let beforeCtx := { ctx with mctx := ti.mctxBefore }
  let afterCtx := { ctx with mctx := ti.mctxAfter }
  let rootLine : RootLine := {
    targetFound := true, pos := req.targetPos, endPos := req.targetEndPos, declName := req.declName,
    position := some target.position, envMode := some envMode, maxHeartbeats := some heartbeats,
    preGoalCount := some ti.goalsBefore.length,
    beforeText := some (← TextState.render beforeCtx ti.goalsBefore),
    beforeStruct := some (← Structural.encode beforeCtx ti.goalsBefore),
    beforeNamed := some (← beforeCtx.runMetaM {} (Named.encodeM ti.goalsBefore)),
    originalAfterText := some (← TextState.render afterCtx ti.goalsAfter),
    originalAfterStruct := some (← Structural.encode afterCtx ti.goalsAfter),
    originalGoalCount := some ti.goalsAfter.length,
    branches := req.branches.size }
  match ti.goalsBefore with
  | [rootGoal] =>
    let authored ← strictCtx.runMetaM {} do
      return (← runSyntaxStep rootGoal [rootGoal] declNames "<authored>" ti.stx false).1
    writeLine out { rootLine with authored := some authored }
    for h : index in [0:req.branches.size] do
      let request := req.branches[index]
      let line ← strictCtx.runMetaM {} do
        let (branch, after?) ← runTextStep env rootGoal [rootGoal] declNames request.tactic true
        match after? with
        | some after =>
          if branch.strictOk && !after.isEmpty && !request.continuations.isEmpty then
            -- fix1: every continuation starts from the whole saved state, the name generator and
            -- the caches included, so that it sees exactly what the first one saw. (`saveState` and
            -- `restore` keep the name generator and the caches; in the first Exp69 pilot two of
            -- 5,434 continuations then depended on the order.)
            let savedCore ← getThe Core.State
            let savedMeta ← getThe Meta.State
            let mut steps : Array StepRecord := #[]
            for text in request.continuations do
              set savedCore
              set savedMeta
              steps := steps.push (← runTextStep env rootGoal after declNames text false).1
            set savedCore
            set savedMeta
            return ({ index, branch, continued := true, continuations := steps } : BranchLine)
          else
            return ({ index, branch, continued := false, continuations := #[] } : BranchLine)
        | none => return ({ index, branch, continued := false, continuations := #[] } : BranchLine)
      writeLine out line
    writeLine out ({ branches := req.branches.size } : EndLine)
  | _ =>
    writeLine out rootLine
    writeLine out ({ branches := 0 } : EndLine)

unsafe def elaborateContinue (req : ContinueRequest) : IO Unit := do
  let source : FilePath := ⟨req.source⟩
  let output : FilePath := ⟨req.output⟩
  if let some parent := output.parent then IO.FS.createDirAll parent
  let out ← IO.FS.Handle.mk output .write
  let input ← IO.FS.readFile source
  enableInitializersExecution
  let inputCtx := Parser.mkInputContext input source.toString
  let (header, parserState, messages) ← Parser.parseHeader inputCtx
  let (env, messages) ← processHeader header {} messages inputCtx
  if messages.hasErrors then throw <| IO.userError "Exp69 source header failed"
  let env := env.setMainModule (← moduleNameOfFileName source none)
  let commandState := { Command.mkState env messages {} with infoState.enabled := true }
  let first ← Language.Lean.processCommands inputCtx parserState commandState none
  let snaps := collectSnapshots first #[]
  let mut previousEnv := commandState.env
  let mut found : Array Target := #[]
  for h : index in [0:snaps.size] do
    let snap := snaps[index]
    if let some tree := snap.elabSnap.infoTreeSnap.get.infoTree? then
      let (_, st) ← (findTop tree req.targetPos req.targetEndPos index previousEnv).run { found }
      found := st.found
    previousEnv := snap.elabSnap.resultSnap.get.cmdState.env
  match found.toList with
  | [target] => continueTarget target req out
  | [] =>
    writeLine out ({ targetFound := false, pos := req.targetPos, endPos := req.targetEndPos,
                     declName := req.declName } : RootLine)
    writeLine out ({ branches := 0 } : EndLine)
  | rows => throw <| IO.userError s!"Exp69 ambiguous TacticInfo target: {rows.length}"

end Exp69

open Exp65Strict

unsafe def main (args : List String) : IO Unit := do
  match args with
  | [requestPath] =>
    let text ← IO.FS.readFile requestPath
    let json ← IO.ofExcept (Json.parse text)
    let mode := (json.getObjValAs? String "mode").toOption.getD "measure"
    if mode == "continue" then
      let req : Exp69.ContinueRequest ← IO.ofExcept (fromJson? json)
      Exp69.elaborateContinue req
    else
      let req : Request ← IO.ofExcept (fromJson? json)
      if req.mode == "header" then checkHeader req
      else if req.mode == "measure" then elaborate req
      else throw <| IO.userError s!"unknown mode {req.mode}"
  | _ => throw <| IO.userError "usage: <request.json>"
