// Run:  dotnet run -c Release --project docs/research/phase2_experiments   (needs .NET 8 SDK)
// Output of the audited commit is stored in expected_output_f1de9ce.txt.
var L4 = new[] { "CMA0003" }; var L5 = new[] { "CMA0004" }; var L45 = new[] { "CMA0003", "CMA0004" };
var B = new[] { "CMA0001" }; var FP = new[] { "CMA0002" }; var MI = new[] { "CMA0005" }; var CC = new[] { "CMA0006" }; var K = new[] { "CMA0007" };

// ===== LCOM4 =====
H.One("EXP-1a LCOM4 caller declared BEFORE callee (true=1)", "class C { int _f;\n public void Caller() { Helper(); }\n void Helper() { _f++; } }", L4);
H.One("EXP-1b LCOM4 callee declared BEFORE caller, same semantics (true=1)", "class C { int _f;\n void Helper() { }\n public void Caller() { Helper(); } }", L4);
H.One("EXP-1c LCOM4 chain X calls Y calls Z, declared Z,Y,X (true=1)", "class C { int _f;\n void Z() { }\n void Y() { Z(); }\n public void X() { Y(); } }", L4);
H.One("EXP-1d LCOM4 star: A calls B and C; B,C declared first (true=1)", "class C { int _f; void B() { } void Cc() { } public void A() { B(); Cc(); } }", L4);
H.One("EXP-1e LCOM4 star, A declared first (true=1)", "class C { int _f; public void A() { B(); Cc(); } void B() { } void Cc() { } }", L4);
H.One("EXP-1f LCOM4 this.H() with H declared first (true=1)", "class C { int _f; void H() { } public void A() { this.H(); } }", L4);
H.One("EXP-1g LCOM4 event handler wired by method group (call edge absent; arguably 1)", "class C { int _f; event Action E; public void Wire() { E += Handler; } void Handler() { } }", L4);
H.One("EXP-1h LCOM4 4 instance methods touching nothing (4 by design)", "class C { int _f; public void A() { } public void B() { } public void C2() { } public void D() { } }", L4);
// ===== records / implicit methods =====
H.One("EXP-2a positional record, one explicit method using both props (true=1)", "public record P(int X, int Y) { public int Sum() => X + Y; }", L45);
H.One("EXP-2b control: plain class, TWO methods using both props (true=1)", "public class P { public int X {get;set;} public int Y {get;set;} public int Sum() => X + Y; public int Dif() => X - Y; }", L45);
H.One("EXP-2c record struct", "public record struct Q(int X, int Y) { public int Sum() => X + Y; }", L45);
H.One("EXP-2d record with NO explicit methods", "public record R(int X, int Y);", L45);
// ===== LCOM5 =====
H.One("EXP-3a LCOM5 2 methods, 3 fields, none accessed (k/(k-1)=2.0)", "class C { int a, b, c; public void M1() { } public void M2() { } }", L5);
H.One("EXP-3b LCOM5 2 methods, 1 field, only M1 touches it (hand 1.0)", "class C { int a; public void M1() { a++; } public void M2() { } }", L5);
H.One("EXP-3c LCOM5 2 methods both touching the only field (hand 0; note negative zero)", "class C { int a; public void M1() { a++; } public void M2() { a--; } }", L5);
H.One("EXP-3d LCOM5 3 methods/2 fields M1{a} M2{b} M3{a,b}: (4-6)/(2-6)=0.5", "class C { int a, b; public void M1() { a++; } public void M2() { b++; } public void M3() { a++; b++; } }", L5);
// ===== partial types =====
H.Run("EXP-4a coupling, deps in canonical file a.cs (3 BCL types)", new[] { ("/p/a.cs", "partial class C { void M() { var x = new System.Text.StringBuilder(); var y = new System.IO.StringReader(\"\"); var z = new System.Random(); } }"), ("/p/b.cs", "partial class C { }") }, K);
H.Run("EXP-4b identical code placed in NON-canonical file b.cs (should be 3)", new[] { ("/p/a.cs", "partial class C { }"), ("/p/b.cs", "partial class C { void M() { var x = new System.Text.StringBuilder(); var y = new System.IO.StringReader(\"\"); var z = new System.Random(); } }") }, K);
H.Run("EXP-4c user part 'views/MainWindow.xaml.cs' + generated 'obj/.../MainWindow.g.cs' (generated sorts first)", new[] { ("/proj/views/MainWindow.xaml.cs", "partial class W { int _a; void Handler() { _a++; } void Other() { } }"), ("/proj/obj/Debug/MainWindow.g.cs", "partial class W { int _b; void InitializeComponent() { _b++; } }") }, new[] { "CMA0003", "CMA0004", "CMA0007" });
H.Run("EXP-4d same, user file sorts first ('Views' < 'obj')", new[] { ("/proj/Views/MainWindow.xaml.cs", "partial class W { int _a; void Handler() { _a++; } void Other() { } }"), ("/proj/obj/Debug/MainWindow.g.cs", "partial class W { int _b; void InitializeComponent() { _b++; } }") }, new[] { "CMA0003", "CMA0004", "CMA0007" });
// ===== class coupling =====
H.One("EXP-5a coupling with 3 UNRESOLVED types (compilation errors ignored)", "class C { Missing1 a; Missing2 b; void M() { var q = new Missing3(); } }", K, null, true);
H.One("EXP-5b coupling counts BCL types (List, Console, Math)", "class C { System.Collections.Generic.List<int> a; void M() { System.Console.WriteLine(System.Math.Max(1,2)); } }", K);
H.One("EXP-5c coupling: 7 BCL types (Console, Math, Exception, InvalidOperationException, Func, Action, Random)", "class C { void M() { try { Console.WriteLine(Math.Max(1,2)); } catch (Exception e) { throw new InvalidOperationException(); } Func<int> f = () => 1; Action a = () => {}; var r = new Random(); } }", K);
// ===== which members are analysed; entity naming =====
H.One("EXP-6 CC by member kind: ctor, get, set, expr-bodied prop, indexer, operator, dtor, method w/ local fn+lambda", "class C { bool A, B; int _f;\n public C(bool x) { if (x && A) _f = 1; }\n public int P1 { get { return A ? 1 : 2; } set { if (value > 0 && B) _f = value; } }\n public int P2 => A && B ? 1 : 2;\n public int this[int i] => A ? i : 0;\n public static C operator +(C l, C r) { return l.A || r.A ? l : r; }\n ~C() { if (A || B) _f = 0; }\n public int M() { int Local(int z) { return z > 0 ? 1 : 0; } System.Func<int,int> f = q => q > 1 ? 1 : 0; return Local(1) + f(2); } }", CC);
H.One("EXP-8 names in messages: generic class ctor and accessors", "class G<T> { int _f; public int P { get { return _f > 1 ? 1 : 0; } set { if (value > 3 && _f > 0) _f = value; } } public G(int a,int b,int c,int d,int e) { } }", new[] { "CMA0002", "CMA0006", "CMA0007" });
H.One("EXP-9 FPC scope: ext method, record/class primary ctor, operator, indexer, local fn", "static class E { public static int Ext(this string s, int a, int b = 1, params int[] c) => 0; }\nrecord R(int A, int B, int C, int D, int E);\nclass PC(int a, int b, int c, int d, int e) { }\nclass C { public static C operator +(C a, C b) => a; public int this[int i, int j, int k] => 0; void M() { void Loc(int a, int b, int c, int d, int e) { } } }", FP);
// ===== Cyclomatic complexity conventions =====
H.One("EXP-7a switch STATEMENT with default (conventional CC=3)", "class C { int M(int x) { switch (x) { case 1: return 1; case 2: return 2; default: return 0; } } }", CC);
H.One("EXP-7b switch EXPRESSION with discard arm, same logic (consistent would be 3)", "class C { int M(int x) => x switch { 1 => 1, 2 => 2, _ => 0 }; }", CC);
H.One("EXP-7c patterns and/or, when guards, catch-when, ??=  (what is counted?)", "class C { string s; int M(int x) { if (x is > 0 and < 10) return 1; if (x is 5 or 6) return 2;\n switch (x) { case int y when y > 100: return 3; } try { } catch (System.Exception e) when (e != null) { } s ??= \"a\"; return 0; } }", CC);
H.One("EXP-7d baseline: empty method (1), if/else-if/else (3)", "class C { void E() { } int A(int a) { if (a > 0) return 1; else if (a < 0) return 2; return 3; } }", CC);
H.One("EXP-7e foreach + ?. + ?? (1 + foreach + ?. + ?? + ?. + ?? = 6)", "class C { int M(string[] a, C c) { int n = 0; foreach (var s in a) { n += s?.Length ?? 0; } return n + c?.M(a) ?? 0; } }", CC, null, true);
// ===== Bumpy Road (syntax-only; hand calculations in METRIC_VALIDATION.md) =====
string P(int n, int d) => string.Join("\n", Enumerable.Range(0, n).Select(i => new string(' ', d) + "Console.WriteLine(" + i + ");"));
H.One("B-1 one bump: if{ if{ s1;s2;s3 } } (hand 4/189*10=0.21)", "class C { void M(bool a, bool b) { if (a) {\n  if (b) {\n    Console.WriteLine(1);\n    Console.WriteLine(2);\n    Console.WriteLine(3);\n  } } } }", B);
H.One("B-2 same, other brace style + blank lines + comments (invariant: 0.21)", "class C { void M(bool a, bool b) { if (a) {\n\n  // comment\n  if (b) {\n\n    Console.WriteLine(1);\n    Console.WriteLine(2);\n\n    Console.WriteLine(3);\n  }\n }\n} }", B);
H.One("B-3 same, inner statements packed on ONE line (formatting-sensitive: 0.05)", "class C { void M(bool a, bool b) { if (a) {\n  if (b) { Console.WriteLine(1); Console.WriteLine(2); Console.WriteLine(3); }\n} } }", B);
H.One("B-4 B-1 wrapped in lock (nesting hidden)", "class C { void M(bool a, bool b, object o) { lock (o) { if (a) {\n  if (b) {\n    Console.WriteLine(1);\n    Console.WriteLine(2);\n    Console.WriteLine(3);\n  } } } } }", B);
H.One("B-4b logic inside using block (hidden)", "class C { void M(bool a, bool b, IDisposable d) { using (d) {\n  if (a) { if (b) { Console.WriteLine(1); Console.WriteLine(2); } }\n  if (a) { if (b) { Console.WriteLine(1); Console.WriteLine(2); } } } } }", B);
H.One("B-4c same logic without using (hand: 2 bumps, area 1 each: 2*(1+ln2)/18.9 = 0.18)", "class C { void M(bool a, bool b) {\n  if (a) { if (b) { Console.WriteLine(1); Console.WriteLine(2); } }\n  if (a) { if (b) { Console.WriteLine(1); Console.WriteLine(2); } } } }", B);
H.One("B-5 nesting inside lambda (not descended)", "class C { void M(bool a, bool b) { Action f = () => {\n  if (a) { if (b) { Console.WriteLine(1); Console.WriteLine(2); } } }; } }", B);
H.One("B-6 top-level try{ if{..} } (try counts as a level; hand 0.05)", "class C { void M(bool a) { try { if (a) { Console.WriteLine(1); Console.WriteLine(2); } } catch { } } }", B);
H.One("B-7 'keyboard' switch, 4 cases each with one if (hand 4*(1+ln4)/18.9=0.51)", "class C { void M(int key, bool shift) { switch (key) {\n case 1: if (shift) { Console.WriteLine(1); } break;\n case 2: if (shift) { Console.WriteLine(2); } break;\n case 3: if (shift) { Console.WriteLine(3); } break;\n case 4: if (shift) { Console.WriteLine(4); } break; } } }", B);
H.One("B-8 two bumps, 2 lines each (hand 4*(1+ln2)/18.9=0.36)", "class C { void M(bool a, bool b) {\n  if (a) { if (b) {\n    Console.WriteLine(1); Console.WriteLine(2);\n  } }\n  Console.WriteLine(9);\n  if (a) { if (b) {\n    Console.WriteLine(3); Console.WriteLine(4);\n  } } } }", B);
H.One("B-9 saturation: 100 statements at depth 3", "class C { void M(bool a, bool b, bool c) { if (a) { if (b) { if (c) {\n" + P(100, 4) + "\n} } } } }", B);
H.One("B-9b saturation: 4 regions x 25 statements at depth 2", "class C { void M(bool a, bool b) {\n" + string.Join("\n", Enumerable.Range(0, 4).Select(r => "  if (a) { if (b) {\n" + P(25, 4) + "\n  } }")) + "\n} }", B);
H.One("B-10 else-if chain, nested if in each of 3 branches (hand 3*(1+ln3)/18.9=0.33)", "class C { void M(int k, bool b) {\n  if (k == 1) { if (b) { Console.WriteLine(1); Console.WriteLine(2); } }\n  else if (k == 2) { if (b) { Console.WriteLine(3); Console.WriteLine(4); } }\n  else if (k == 3) { if (b) { Console.WriteLine(5); Console.WriteLine(6); } } } }", B);
H.One("B-11 flat / expression-bodied / empty methods: zero score is never emitted", "class C { int A() => 1; void E() { } void F(int x) { Console.WriteLine(x); } }", B);
// ===== Maintainability Index =====
H.One("MI-1 Add(a,b){return a+b;} HV=8 CC=1 LOC=1: (171-5.2ln8-0.23)/171*100 = 93.54", "class C { int Add(int a, int b) { return a + b; } }", MI);
H.One("MI-2 empty method (HV=0, CC=1, LOC=1): 99.87", "class C { void E() { } }", MI);
H.One("MI-3 abstract method: no body, no diagnostic", "abstract class C { public abstract void A(); }", MI);
H.One("MI-4 9-statement method with 3 decisions", "class C { int M(int a, int b, int c) { int r = 0;\n if (a > 0) { r += a * 2; } else if (b > 0) { r += b * 3; }\n for (int i = 0; i < c; i++) { r += i * a + b; }\n r = r > 100 ? 100 : r; return r; } }", MI);
