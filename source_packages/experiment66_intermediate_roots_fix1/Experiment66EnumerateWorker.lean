
import Lean
import Lake

open Lean Elab System
set_option maxHeartbeats 2000000

instance : ToJson String.Pos.Raw where
  toJson n := toJson n.1

namespace Exp66Enumerate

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


/-! ## Exp66 enumeration

Everything above this point is the text rendering of the Exp65 measurement
worker, copied with only the namespace renamed, so the pre-state recorded here
is the pre-state the measurement worker renders. Everything below lists the
tactic steps of one source file without executing any tactic. -/

structure NodeRecord where
  commandIndex : Nat
  start : Nat
  stop : Nat
  kind : String
  /-- The node's syntax is a token (for example the `;` between two tactics), not a tactic. -/
  atom : Bool
  parentKind : String
  goalsBefore : Nat
  goalsAfter : Nat
  firstInSequence : Bool
  goalIsBlockStart : Bool
  blockIsFirstInCommand : Bool
  theoremStart : Bool
  parentDecl : Option String := none
  spanCount : Nat := 0
  text : String := ""
  beforeText : Option String := none
deriving ToJson

structure DeclRecord where
  name : String
  kind : String
  valueHasSorry : Option Bool := none
deriving ToJson

structure CommandRecord where
  index : Nat
  kind : String
  start : Option Nat := none
  stop : Option Nat := none
  tacticProof : Bool := false
  decls : Array DeclRecord := #[]
deriving ToJson

structure FileResult where
  source : String
  headerOk : Bool
  headerMessages : Array String := #[]
  commands : Array CommandRecord := #[]
  nodes : Array NodeRecord := #[]
deriving ToJson

structure Request where
  source : String
  output : String
deriving FromJson

structure Node where
  ctx : ContextInfo
  ti : TacticInfo
  parentKind : Name
  commandIndex : Nat
  start : Nat
  stop : Nat
  firstInSequence : Bool
  goalIsBlockStart : Bool
  blockIsFirst : Bool

structure EnumState where
  nodes : Array Node := #[]
  /-- Goal of the first outermost tactic block met in the current command. -/
  firstBlockGoal? : Option MVarId := none

abbrev EnumM := StateT EnumState IO

/-- The parent kinds the Exp65 measurement worker accepts when it looks up a root. -/
def lookupKinds : List Name :=
  [``Lean.Parser.Tactic.tacticSeq1Indented, ``Lean.Parser.Tactic.tacticSeqBracketed,
   ``Lean.Parser.Tactic.rewriteSeq]

/-- Position of the first tactic inside a tactic sequence node (as in Exp65). -/
private def firstTacticPos? (seq : Syntax) : Option Nat := Id.run do
  for arg in seq.getArgs do
    if arg.isAtom then continue
    if arg.isOfKind nullKind then
      for item in arg.getArgs do
        if !item.isAtom then return (item.getPos? true).map (·.1)
      return none
    return (arg.getPos? true).map (·.1)
  return none

/-- Record a tactic node whose parent is one of the lookup kinds. The position
flags are computed exactly as in the Exp65 measurement worker. -/
private def considerTactic (ctx : ContextInfo) (ti : TacticInfo) (parent : InfoTree)
    (outer? : Option TacticInfo) (commandIndex : Nat) : EnumM Unit := do
  match parent with
  | .node (Info.ofTacticInfo parentTi) _ =>
    let kind := parentTi.stx.getKind
    if !lookupKinds.contains kind then return
    let some start := ti.stx.getPos? true | return
    let some finish := ti.stx.getTailPos? true | return
    let firstInSequence := firstTacticPos? parentTi.stx == some start.1
    let blockGoal? := outer?.bind fun o => o.goalsBefore.head?
    let goalIsBlockStart := blockGoal?.isSome && blockGoal? == ti.goalsBefore.head?
    let blockIsFirst := blockGoal?.isSome && blockGoal? == (← get).firstBlockGoal?
    modify fun s => { s with nodes := s.nodes.push {
      ctx, ti, parentKind := kind, commandIndex, start := start.1, stop := finish.1,
      firstInSequence, goalIsBlockStart, blockIsFirst } }
  | _ => pure ()

mutual
  private partial def walk (ctx : ContextInfo) (tree parent : InfoTree) (outer? : Option TacticInfo)
      (commandIndex : Nat) : EnumM Unit := do
    match tree with
    | .context inner child =>
      match inner.mergeIntoOuter? ctx with
      | some merged => walk merged child tree outer? commandIndex
      | none => throw <| IO.userError "Exp66 ContextInfo merge failed"
    | .node info children =>
      let mut outer? := outer?
      match info with
      | .ofTacticInfo ti =>
        if outer?.isNone then
          outer? := some ti
          if (← get).firstBlockGoal?.isNone then
            modify fun s => { s with firstBlockGoal? := ti.goalsBefore.head? }
        considerTactic ctx ti parent outer? commandIndex
      | _ => pure ()
      walkChildren ctx children.toList tree outer? commandIndex
    | _ => pure ()

  private partial def walkChildren (ctx : ContextInfo) (children : List InfoTree)
      (parent : InfoTree) (outer? : Option TacticInfo) (commandIndex : Nat) : EnumM Unit := do
    match children with
    | [] => pure ()
    | child :: rest =>
      walk ctx child parent outer? commandIndex
      walkChildren ctx rest parent outer? commandIndex
end

private def walkTop (tree : InfoTree) (commandIndex : Nat) : EnumM Unit := do
  match tree with
  | .context ctx child =>
    match ctx.mergeIntoOuter? none with
    | some merged => walk merged child tree none commandIndex
    | none => throw <| IO.userError "Exp66 top-level ContextInfo merge failed"
  | _ => pure ()

private partial def collectSnapshots (task : Task Language.Lean.CommandParsedSnapshot)
    (out : Array Language.Lean.CommandParsedSnapshot) : Array Language.Lean.CommandParsedSnapshot :=
  let snap := task.get
  let out := out.push snap
  match snap.nextCmdSnap? with
  | some next => collectSnapshots next.task out
  | none => out

private partial def firstOfKind? (stx : Syntax) (k : SyntaxNodeKind) : Option Syntax :=
  if stx.isOfKind k then some stx else stx.getArgs.findSome? (firstOfKind? · k)

/-- The declaration's value is given directly by a `by` block. -/
def tacticProof (cmd : Syntax) : Bool :=
  match firstOfKind? cmd ``Lean.Parser.Command.declValSimple with
  | some v => v[1].isOfKind ``Lean.Parser.Term.byTactic
  | none => false

def declRecord (env : Environment) (n : Name) : DeclRecord :=
  match env.find? n with
  | none => { name := n.toString, kind := "missing" }
  | some (.thmInfo v) => { name := n.toString, kind := "theorem", valueHasSorry := some v.value.hasSorry }
  | some (.defnInfo v) => { name := n.toString, kind := "definition", valueHasSorry := some v.value.hasSorry }
  | some (.opaqueInfo _) => { name := n.toString, kind := "opaque" }
  | some (.axiomInfo _) => { name := n.toString, kind := "axiom" }
  | some _ => { name := n.toString, kind := "other" }

private def sourceText (ctx : ContextInfo) (a b : Nat) : String :=
  (String.fromUTF8? (ctx.fileMap.source.toUTF8.extract a b)).getD ""

unsafe def enumerate (req : Request) : IO Unit := do
  let source : FilePath := ⟨req.source⟩
  let output : FilePath := ⟨req.output⟩
  let input ← IO.FS.readFile source
  enableInitializersExecution
  let inputCtx := Parser.mkInputContext input source.toString
  let (header, parserState, messages) ← Parser.parseHeader inputCtx
  let (env, messages) ← processHeader header {} messages inputCtx
  let write (r : FileResult) : IO Unit := do
    if let some parent := output.parent then IO.FS.createDirAll parent
    IO.FS.writeFile output (toJson r).compress
  if messages.hasErrors then
    let texts ← messages.toList.toArray.mapM fun m => m.toString
    write { source := req.source, headerOk := false, headerMessages := texts }
    return
  let env := env.setMainModule (← moduleNameOfFileName source none)
  let commandState := { Command.mkState env messages {} with infoState.enabled := true }
  let first ← Language.Lean.processCommands inputCtx parserState commandState none
  let snaps := collectSnapshots first #[]
  let mut nodes : Array Node := #[]
  let mut commands : Array CommandRecord := #[]
  for h : index in [0:snaps.size] do
    let snap := snaps[index]
    let mut cmdNodes : Array Node := #[]
    if let some tree := snap.elabSnap.infoTreeSnap.get.infoTree? then
      let (_, st) ← (walkTop tree index).run {}
      cmdNodes := st.nodes
    let envAfter := snap.elabSnap.resultSnap.get.cmdState.env
    let mut names : Array Name := #[]
    for n in cmdNodes do
      if let some d := n.ctx.parentDecl? then
        if !names.contains d then names := names.push d
    if !cmdNodes.isEmpty then
      commands := commands.push {
        index, kind := toString snap.stx.getKind,
        start := (snap.stx.getPos? true).map (·.1), stop := (snap.stx.getTailPos? true).map (·.1),
        tacticProof := tacticProof snap.stx,
        decls := names.map (declRecord envAfter) }
    nodes := nodes ++ cmdNodes
  -- Span counts over the whole file, as the measurement worker's lookup sees them.
  let mut counts : Std.HashMap (Nat × Nat) Nat := {}
  for n in nodes do
    counts := counts.insert (n.start, n.stop) ((counts.getD (n.start, n.stop) 0) + 1)
  let mut records : Array NodeRecord := #[]
  for n in nodes do
    let spanCount := counts.getD (n.start, n.stop) 0
    let seq := n.parentKind == ``Lean.Parser.Tactic.tacticSeq1Indented ||
      n.parentKind == ``Lean.Parser.Tactic.tacticSeqBracketed
    let renderable := seq && spanCount == 1 && n.ti.goalsBefore.length == 1
    let beforeText ← if renderable then
        some <$> TextState.render { n.ctx with mctx := n.ti.mctxBefore } n.ti.goalsBefore
      else pure none
    records := records.push {
      commandIndex := n.commandIndex, start := n.start, stop := n.stop,
      kind := toString n.ti.stx.getKind, atom := n.ti.stx.isAtom, parentKind := toString n.parentKind,
      goalsBefore := n.ti.goalsBefore.length, goalsAfter := n.ti.goalsAfter.length,
      firstInSequence := n.firstInSequence, goalIsBlockStart := n.goalIsBlockStart,
      blockIsFirstInCommand := n.blockIsFirst,
      theoremStart := n.firstInSequence && n.goalIsBlockStart && n.blockIsFirst,
      parentDecl := n.ctx.parentDecl?.map toString, spanCount,
      text := sourceText n.ctx n.start n.stop, beforeText }
  write { source := req.source, headerOk := true, commands, nodes := records }

end Exp66Enumerate

open Exp66Enumerate

unsafe def main (args : List String) : IO Unit := do
  match args with
  | [requestPath] =>
    let text ← IO.FS.readFile requestPath
    let json ← IO.ofExcept (Json.parse text)
    let req : Request ← IO.ofExcept (fromJson? json)
    enumerate req
  | _ => throw <| IO.userError "usage: <request.json>"
