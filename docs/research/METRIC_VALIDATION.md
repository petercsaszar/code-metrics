# METRIC_VALIDATION — Phase 2: metric correctness audit

Audited commit `f1de9ce` (+ docs only). **No analyzer source was modified.** Every behavioural claim marked **[X]** was reproduced by running the real analyzers on synthetic code: `docs/research/phase2_experiments/` (`dotnet run -c Release --project docs/research/phase2_experiments`; recorded output `expected_output_f1de9ce.txt`; experiment IDs below, e.g. EXP-1b). **[C]** = code reading only. **[L]** = literature statement recalled from memory, *not* verified online in this session (the sandbox cannot reach publisher sites) — each needs a citation check before it enters the paper.
Severity/priority use the definitions in the research brief. Nothing here changes a metric definition or threshold; fixes are *proposals* awaiting your approval.

## 0. Summary: is each metric "the named metric"?

| ID | Metric | Verdict | Biggest verified problem |
|---|---|---|---|
| CMA0001 | Bumpy Road | **Project-specific quantitative adaptation** of a code-smell concept (not a published metric) | Formatting- and construct-sensitive; blind to nesting inside `lock/using/lambda/local fn`; saturates at 10 (M5) |
| CMA0002 | Parameter count | Faithful simple count (excl. `this` receiver) | Scope gaps: primary ctors, indexers, operators, local fns (M8) |
| CMA0003 | LCOM4 | Hitz & Montazeri definition **implemented incorrectly** (directed call edges) | Result depends on declaration order (M1); records inflated (M2) |
| CMA0004 | LCOM5 | Henderson-Sellers formula **correct** (hand-verified EXP-3d) | Range is [0,2), not [0,1]; small-class guard too weak (M9) |
| CMA0005 | Maintainability Index | Microsoft-normalised formula **correct**; Halstead and LOC are project-specific operationalisations | Threshold 65 is on a different scale than its literature source (M7) |
| CMA0006 | Cyclomatic complexity | McCabe-style decision counting with implementation conventions | Switch-expression ≠ switch-statement; patterns/guards uncounted (M6) |
| CMA0007 | Class coupling | Adaptation of "distinct coupled types" (CBO-like) | Partial types: wrong/skipped (M3); counts all BCL types (M4) |

## 1. Cross-cutting findings (affect several metrics)

**M3 — Partial types (High, P0) [X].** `ClassAnalyzer.AnalyzeTypeDeclaration` (ClassAnalyzer.cs:26-36) analyses only the "canonical" declaration = first by *ordinal file path*, then start offset.
 (a) If the canonical part is a generated file (`*.g.cs`, `obj/…`), Roslyn skips that tree (`GeneratedCodeAnalysisFlags.None`) and the other parts return early ⇒ **the type is never analysed by LCOM4/LCOM5/Coupling** (EXP-4c: no diagnostics at all; EXP-4d, same code with other path order: 3 LCOM4 components). Ordinal comparison is case-sensitive (`views` > `obj`, `Views` < `obj`), so the outcome depends on directory-name casing/layout — WPF/Avalonia `*.xaml.cs` + `obj/**/*.g.cs`, and source-generated partials (e.g. MVVM toolkits) are the exposed cases.
 (b) `ClassCouplingAnalyzer` takes signature-level types from the symbol (all parts) but visits **bodies/initialisers only of the canonical declaration's syntax** (`classDeclaration.Members`): identical code gives coupling 3 in `a.cs` and **0** in `b.cs` (EXP-4a/4b). Confirms the hypothesis in the brief.
 Fix (proposal): choose the canonical part among non-generated declarations; iterate `DeclaringSyntaxReferences` for bodies. Regression tests need a multi-file helper (current helper is single-tree without paths).

**M-scope — Which members are analysed (Medium, P1) [X].** Method-level analyzers (Bumpy, FPC, CC, MI) register only `MethodDeclaration`, `ConstructorDeclaration`, `get/set/init` accessors (MethodAnalyzer.cs:12-17). **Not analysed:** expression-bodied properties/indexers (`int P => …`), operators, destructors, event `add/remove`, conversion operators, primary-constructor parameters (EXP-6, EXP-9). Lambdas and local functions are folded into the enclosing member (EXP-6). Consequence: the "eligible entity" population (denominator for RQ1/RQ2) must be defined explicitly; today it is implicit.

**M-naming — Entity names (Medium, P0 for Phase 4) [X].** The message carries only `identifier.Text`: accessors are reported as `get`/`set`/`init`; constructors as the class name under "Method"; generic classes lose arity (`G<T>` → `G`); no namespace/overload/file. Downstream entity identity is therefore ambiguous (details in Phase 4).

**M12 — Rounding (Low-Med, P1) [C].** C# compares unrounded values; messages carry 2-decimal rounded values (`{1:F2}`, `Math.Round(x,2)`). Threshold sweeps and Python filters can only see rounded values. Also `-0.00` can be printed for LCOM5 (negative zero, EXP-2b/3c) — unmatched by the Python regex `[\d.]+`; only reachable when threshold < 0 (not in production configs).

**M11 — Test-suite quality (Medium, P1) [C].** Baseline: `dotnet test` → **80 total, 80 passed, 0 failed, 0 skipped** (.NET SDK 8.0.134 installed from the Ubuntu archive for this audit). But: tests and the behaviour they pin were introduced **in the same commit** as the "bug fixes" (`f31c4a2`, AI co-authored); the helper compiles a single path-less tree, so partial/generated code is untestable; `MaintainabilityIndexAnalyzerTests.ComputeMI` is a copy of the production formula ("Mirrors the exact formula…", l.292) so it cannot detect a wrong formula; there are **no tests** for records, partial types, call-order independence, switch expressions, patterns, primary constructors, event handlers or unresolved types. Build warnings: RS1030 ×2 (`Compilation.GetSemanticModel` inside analyzers, in LCOM4/LCOM5 — a Roslyn-documented source of inconsistent results in IDE hosts; benign in this CLI) and RS2000 for all 7 rules because `AnalyzerReleases.*.md` are empty — contrary to `.claude/CLAUDE.md`, this is a *warning*, the build passes.

## 2. Per-metric audit

### 2.1 Bumpy Road (CMA0001) — adaptation, not a standard metric
*Concept source:* "Bumpy Road Ahead" code smell (CodeScene; bumps = separate chunks of deeply nested conditional logic) **[L]**; the ICAI paper cites it as [5] and implemented *mean statement nesting depth*. HEAD (rewrite `38747cf`, then fix-ups) is a different quantity.
*Implemented formula* [C, hand-verified X]: statements get depth = enclosing control constructs (+1 for a control statement itself; `try/catch/finally` add a level but are not entries; `else if` stays at the `if`'s level). Anchors = control statements with depth ≥ 2. Region = all entries with depth ≥ 2 inside the anchor's line span; overlapping regions merged by line overlap (not re-merged transitively). Per region: area = Σ over **statement start lines** of (maxDepth − 1). `score = min(10, 10 × (Σarea × (1 + ln(#regions))) / 189)`. Strict `>` threshold on the unrounded score.
*Hand calculations vs analyzer (independent derivations):* B-1 4/189×10 = **0.21 ✓**; B-4c 2·(1+ln2)/18.9 = **0.18 ✓**; B-7 4·(1+ln4)/18.9 = **0.51 ✓**; B-8 4·(1+ln2)/18.9 = **0.36 ✓** (my first hand value 0.54 was a mis-specified example, not an analyzer error); B-10 3·(1+ln3)/18.9 = **0.33 ✓**. So the implementation is internally consistent with its stated formula.
*Findings:*
- **M5a Formatting sensitivity [X]:** brace style, blank lines and comments do not matter (B-2 = B-1 = 0.21), but packing statements on one line changes the score 4× (B-3 = 0.05). Area counts statement *start lines*, not statements.
- **M5b Blind spots [X]:** nesting inside `lock`, `using`, `fixed`, `checked`, `unsafe`, labelled statements, local functions, lambdas/anonymous methods is **not descended** (default branch adds the statement as a leaf): B-4/B-4b/B-5 produce no diagnostic although B-1/B-4c do. `using`/`lock` are common in student I/O and threading code ⇒ systematic false negatives.
- **M5c Zero scores are invisible [X]:** a method with no bump returns before reporting, so score 0 is never emitted even with threshold −1 (B-11). The population of "scored methods" cannot be recovered from diagnostics (Phase 3/4).
- **M5d Saturation [X]:** 100 depth-3 statements → 10.00; 4×25 depth-2 statements → 10.00 (B-9/9b). The cap discards all variation in the upper tail; the constant 189 is justified only by a source comment ("3 bumps, avg depth 3, 15 lines each") — **no empirical or theoretical derivation** exists in repo or history.
- **M5e Concept fit [L/I]:** CodeScene's smell requires *multiple* bumps; this score is also driven by a single large nested region (conflates "bumpy road" with "deep nesting"). The `log` multi-bump factor is an ad-hoc choice.
- **M5f Threshold transfer:** paper thresholds (4 general / 2 student) were on *mean depth*; HEAD's threshold 2 is on a 0–10 normalised-area scale (`>2` ⇔ Σarea·(1+ln n) > 37.8). The numeric value must not be presented as the paper's calibrated value.
- Switch with one `if` per case (key handling) forms one bump per case (B-7, anchor depth 2) — the instructors' "keyboard input / direction-dependent logic" false-positive class is structurally produced by this rule.
*Verdict:* valid only as a **named custom heuristic** ("nested-region score"); report it as such. P0 for validity of Bumpy results: decide (a) keep as heuristic and document limits, or (b) re-specify. Not decided here.

### 2.2 Function Parameter Count (CMA0002)
Count of declared parameters, excluding the `this` receiver of extension methods; optional, `params`, `ref/out/in` all count (EXP-9: `Ext(this s, a, b=1, params c)` → 3). Constructors included (reported as "Method"). Strict `>`.
**M8 [X]:** primary constructors of records and classes (`record R(int A,…,E)`, `class PC(int a,…)`), indexers (`this[int,int,int]`), operators, local functions and lambdas are **not counted**. Positional records are a common student idiom ⇒ undercount. Accessors skipped by design.
Justification for exclusions/threshold: paper cites Clean Code (0–2 ideal); the student threshold 2 follows that; the repo's 4 (and default 2) are unexplained (F3). Framework-mandated signatures (`override`, interface implementations, event handlers `(object, EventArgs)`, Unity callbacks) are **not** exempted — an unevaluated source of false positives; no data yet.

### 2.3 LCOM4 (CMA0003)
*Definition:* number of connected components in the graph whose nodes are the class's methods, with an edge when two methods access a common attribute or one calls the other (Hitz & Montazeri 1995) **[L]**. Implementation: nodes = non-static `MethodKind.Ordinary` methods of the type; shared-member edges symmetric; call edges collected from `InvocationExpressionSyntax` only.
- **M1 Order dependence (High, P0) [X].** Call edges are added **one-way** (`methodGraph[caller].Add(callee)`), shared-member edges both ways, and components are counted by DFS over *outgoing* edges in declaration order. Identical semantics, different order: EXP-1a caller-first → 1 (correct); EXP-1b callee-first → **2**; EXP-1c reverse chain → **3**; EXP-1d star with callees first → **3**, EXP-1e caller first → 1. The value is thus a function of source layout (helpers above callers is a common style). **Proposed fix:** insert both directions (or union-find). Mathematically LCOM4 is a property of the undirected graph; the current number is not.
- **M2 Records (High, P0) [X].** `GetMembers()` includes compiler-synthesised ordinary methods of records (`Equals` ×2, `GetHashCode`, `ToString`, `PrintMembers`, `Deconstruct`, `<Clone>$`). They access nothing ⇒ each is an isolated component: positional record with one real method → **8 components** (true 1); `record struct` → 7; record with no explicit method → **7** (EXP-2a/2c/2d), i.e. every positional record exceeds the C# student threshold 4 (and the 8-component case also Python's 7). Same inflation of `k` in LCOM5 (1.05/1.00/1.17). **Proposed fix:** exclude `IsImplicitlyDeclared` methods in LCOM4/LCOM5.
- **M10 Event wiring (Medium, P1) [X].** `E += Handler` (method group) creates no edge: EXP-1g → 2 components. WPF/Unity/Godot code is event-heavy; handlers referencing shared fields are linked, handlers that only delegate are not.
- Design choices to document (not bugs): constructors, accessors, static methods excluded; properties are *attributes* (accessed via property, not backing field); inherited members ignored (only members declared in the type count); `other._field` counts as shared access (checked in an earlier throwaway run, not in the saved experiments); methods touching nothing are singleton components (EXP-1h → 4).
- Threshold: strict `>` on an integer; student threshold 4 means ≥5 components. Small classes: guard is only ≥2 methods and ≥1 tracked member — weak for the "small classes" feedback (a 2-method/1-field class cannot exceed 2 anyway, so LCOM4 is naturally robust here; the concern is rather LCOM5).

### 2.4 LCOM5 (CMA0004)
Henderson-Sellers: `LCOM5 = (Σμ(A_j)/l − k)/(1 − k)`; implemented as `(a − kl)/(l − kl)` with `a = Σ_methods |attributes accessed|`, `l` = tracked attributes (instance fields + instance non-indexer properties, backing fields excluded), `k` = non-static ordinary methods. **Formula correct**: EXP-3d hand value 0.5 = analyzer 0.50 ✓ (equals the paper's formula, Methodology §3.1.3).
- **M9a Range [X]:** if some attributes are accessed by no method the value exceeds 1 (EXP-3a → **2.00** = k/(k−1)); the "[0,1]" interpretation in the paper text ("approaches 1 … approaches 0") is only true when every attribute is used. Any distribution/figure must handle values in (1,2].
- **M9b Small classes [X]:** minimum guard is `k ≥ 2, l ≥ 1`; a 2-method, 1-field class where one method touches the field scores **1.0** (EXP-3b) and is flagged at 0.5. The guard does **not** address the instructors' small-class concern; the metric is also undefined at k=1 (skipped) and degenerate for k=2,3. Options (decision needed): minimum k (e.g. ≥3–4), minimum l, or report-but-flag "low-confidence".
- Constructors/accessors excluded from `k` although constructors write most fields (design choice; makes DTO-with-two-helpers classes look incohesive). Records: see M2. Static/const excluded. Inherited members excluded. Partial: see M3.

### 2.5 Maintainability Index (CMA0005)
Formula `MI = max(0, (171 − 5.2 ln HV − 0.23 CC − 16.2 ln LOC)·100/171)` — Oman & Hagemeister 1992 (without comment term) in the Microsoft normalisation **[L]**; matches the paper (§3.1.4). Zero guards: `ln` terms skipped for HV=0 / LOC=0. Upper bound 100 reachable only analytically (empty method 99.87, EXP: MI-2). Hand check MI-1: `{ return a+b; }` → HV = 4·log2 4 = 8, CC=1, LOC=1 → (171 − 10.813 − 0.23)/171·100 = **93.54 ✓** (analyzer 93.54).
- **Logical LOC (precise definition) [C]:** number of `StatementSyntax` descendants of the body excluding `BlockSyntax`, minimum 1 (expression-bodied = 1; no body = not analysed). It counts statements inside lambdas/local functions, and counts several statements on one line separately. **Not demonstrated equal to Visual Studio's "executable lines"**; the code comment claiming so is unsupported — do not claim compatibility in the paper.
- **Halstead [C]:** operators = binary/unary kinds, `?:` (also every `if`), `??`, invocations (by method *name*), assignments (by kind — compound assignments lose their operator), ++/--, loops, branches, `return`; operands = locals, parameters, fields, properties, literals (literal `null` and string "null" collide; `1`/`"1"` collide). Not counted: `switch`, `try/catch`, `throw`, `new`, conversions, lambdas, `await`, member-access, `this`, types. This is a **project-specific operationalisation**, not Microsoft's; volume `N·log2(n)` is standard.
- **M7 Threshold scale (High, P0 for interpretation) [X + L].** HEAD compares the *normalised 0–100* value with 65. In the original raw scale Oman & Hagemeister's bands are 65/85; Visual Studio's normalised bands are 0–9 / 10–19 / 20–100 **[L, verify]**. Raw 65 ≙ normalised 38.0; normalised 65 ≙ raw 111.2. Python reference table (HV, CC, LOC → MI): (60,2,4)→74.1, (150,3,6)→67.4, (300,4,9)→**61.3**, (500,5,12)→56.9, (2000,12,35)→41.6. Experiment MI-4 (a 9-statement method with 3 decisions) → **62.68**, i.e. flagged. So threshold 65 labels ordinary 9-statement student methods as "low maintainability". If the paper's MI came from `Metrics.exe` (normalised scale, same 65) the issue is *inherited*, not new (OPEN-2).
- Comparability with the paper: LOC (physical→logical), Halstead and CC all changed ⇒ MI values are **not comparable** with the publication (F1).
- Display value rounded to 2 decimals; comparison unrounded.

### 2.6 Cyclomatic Complexity (CMA0006)
Counts, per non-implicit `IOperation` in the member (+1 baseline): `IConditionalOperation` (**both `if` statements and `?:`**), loops (`for/foreach/while/do`), non-default case clauses, `SwitchExpressionArm`, `catch`, `??`, `?.`, `&&`, `||`. Verified: empty method 1, if/else-if/else 3 (EXP-7d); ctor `if (x && A)` = 3; `get` 2; `set` 3 (EXP-6). Local functions and lambdas add to the enclosing member (EXP-6: 3).
- **Reported "default excluded" correction — partially true [X]:** `switch` *statement* with `default` → CC 3 (default not counted, EXP-7a) but the equivalent `switch` *expression* with discard arm → **4** (EXP-7b): the discard arm *is* counted. Inconsistent convention (M6a).
- **M6b Uncounted decisions [X]:** pattern combinators `and`/`or` (`x is >0 and <10`), `when` guards on `case`/`catch`, `??=`, and `finally` contribute 0, whereas `&&`/`||` contribute +1 (EXP-7c = 5 where a boolean-operator-equivalent count would be ≥9). Defensible as a convention, but must be stated; pattern-heavy modern C# is under-counted relative to classic C#.
- `?.` counts +1 per occurrence (a chain `a?.b?.c` = +2) — implementation convention, not McCabe.
- Not equal to the "number of linearly independent paths" of a CFG in general; it is a *decision-point count*. Boundary `>` strict; student threshold 6 ⇒ ≥7 flagged.
- Framework-specific over-scoring (state machines, input handling via `switch`/`if` chains, Unity `Update`) is expected but **not measured yet** (Phase 5/10).

### 2.7 Class coupling (CMA0007)
Distinct named types referenced by: base type, interfaces, type-parameter constraints, type/method attributes, field/property/event types, method return and parameter types (incl. constructors), and in executable code: invocation target's containing/return/parameter types, `new`, property/field/event/member references (containing + member type), locals, parameters, array creation, conversions, `is`/`typeof`/`catch`/`throw`/delegate creation; generics expanded to type arguments; tuple elements; containing types removed (self/outer). Arrays/pointers reduced to element type; type parameters, `dynamic`, anonymous and `[CompilerGenerated]`/`[GeneratedCode]` types ignored.
- **M4 What counts as a dependency (Medium-High, P1) [X]:** only primitives/`string`/`object`/`Nullable`/`DateTime`/a few collection interfaces/`IDisposable`… are ignored (IsIgnoredType). **All other BCL/framework types count**: `Console`, `Math`, `Exception`, `Random`, `Func<>`, `Action`, `List<>`, `Type`… (EXP-5b: 3; EXP-5c: 7). Hence the instructors' "standard library dependencies" complaint is a direct consequence of the definition. Unity/WPF/Avalonia types count too. **Not a blanket-exclusion candidate without data:** propose emitting *both* total coupling and "project-internal" coupling (types declared in the analysed solution) as separate columns, then decide from distributions. Note the invocation rule also counts the *parameter types of the called method* (not only what the caller supplies).
- **M4b Unresolved types [X]:** error types are counted as ordinary dependencies (EXP-5a: 3 unresolved types → 3), so a broken compilation (missing packages, Unity DLLs) yields plausible numbers with no flag (F4).
- **M3** partial types: see §1.
- Not covered: attributes on fields/properties/parameters; operators/destructors/indexer *bodies* other than accessors/expression bodies; field initialisers of properties in non-canonical parts.
- Equivalence to Microsoft's "Class Coupling" (the paper's likely source) is **unestablished**; do not describe the new value as the same metric.

## 3. Effect on the comparability of results with the previous publication
Changed since the paper: Bumpy Road definition; CC/MI/Coupling provenance; LCOM4 graph/members (static excluded, properties via operations, ctor/accessor scope, records); LOC definition; message formats. Consequence (D-2): longitudinal and cross-publication claims may only be made *within* one frozen analyzer commit.

## 4. Regression-test specification (derived independently of the implementation; to be implemented after approval, Phase 7)
| Test | Input | Expected (by hand) |
|---|---|---|
| LCOM4 order-independence | EXP-1a/b/c/d/e/f sources | 1 component each |
| LCOM4 record | `record P(int X,int Y){ int Sum()=>X+Y; }` + ≥1 other real method | components = 1 (implicit methods ignored) |
| LCOM5 formula | EXP-3d | 0.5; EXP-3a → 2.0 (documented range); EXP-3c → 0 (no `-0.00`) |
| Partial/generated | EXP-4a/4b/4c (multi-file helper with paths) | same coupling in a.cs or b.cs; type analysed regardless of path casing/generated part |
| Switch convention | EXP-7a vs 7b | equal (3 and 3) once a convention is chosen |
| Bumpy | B-1 0.21; B-2 0.21; B-3 (decision: formatting-invariance) ; B-4 = B-1 if `lock/using` handled; B-7 0.51; B-8 0.36; B-10 0.33 | per hand formulas in §2.1 |
| MI | MI-1 93.54; MI-2 99.87 | independent of the test-side copy of the formula |
| FPC scope | EXP-9 | decide whether primary-ctor/indexer parameters count |
| Unresolved types | EXP-5a | analysis flagged "incomplete" (F4), not silently counted |

## 5. Prioritised action list from Phase 2
**P0:** M1 LCOM4 symmetry · M2 implicit record methods · M3 partial/generated selection + coupling bodies · M5 decision on Bumpy Road status (+ M5b/M5c) · M7 MI threshold scale · F2/F3/F4 from Phase 1 · structured export of *all* values with stable entity IDs (M-naming, M5c).
**P1:** M4 coupling definition variants · M6 CC convention statement/consistency · M8 FPC scope · M9 LCOM5 range/small-class policy · M10 event-handler edges · M11 independent tests · M12 rounding/precision in export.
**P2:** RS1030 refactor, release-tracking files, doc drift. **P3:** new metrics (Phase 6).

## 6. Open decisions for the author (none applied)
1. Bumpy Road: keep as documented custom heuristic, or re-specify (e.g. CodeScene-like bump count/size)? 2. MI threshold: keep 65 on the normalised scale (as in the paper) or re-derive/re-justify? 3. Coupling: add a project-internal variant? 4. LCOM5 small-class minimum. 5. Count primary-constructor parameters in FPC? 6. Fix M1/M2/M3 now (P0, behaviour-changing ⇒ new analyzer version/commit before any data collection)?
