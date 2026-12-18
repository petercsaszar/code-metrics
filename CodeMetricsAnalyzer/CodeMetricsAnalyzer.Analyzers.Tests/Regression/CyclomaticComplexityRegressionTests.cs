using CodeMetricsAnalyzer.Analyzers.Configurations;
using CodeMetricsAnalyzer.Analyzers.Diagnostics;
using CodeMetricsAnalyzer.Analyzers.Tests.Helpers;
using Xunit;

namespace CodeMetricsAnalyzer.Analyzers.Tests.Regression;

/// <summary>
/// Regression tests for the Cyclomatic Complexity counting inconsistency (METRIC_VALIDATION.md M7).
/// The analyser's documented convention (commit f31c4a2) is: 1 + number of decision points, where the
/// catch-all branch of a multi-way selection (switch `default`) is NOT a decision point.
/// A switch expression's unguarded discard arm is the same catch-all branch and must follow the same convention.
/// </summary>
public class CyclomaticComplexityRegressionTests
{
    private static CyclomaticComplexityAnalyzer Analyzer() => new(new AnalyzerConfiguration
    { CyclomaticComplexityAnalysis = new CyclomaticComplexityAnalysisConfiguration { MaximumComplexity = 0 } });

    private static async Task<double> CcAsync(string method)
    {
        var source = "using System; class K { " + method + " }";
        var d = (await RoslynTestHelper.GetAnalyzerDiagnosticsAsync(source, Analyzer()))
            .Where(x => x.Id == DiagnosticIdentifiers.CyclomaticComplexity).ToList();
        return RoslynTestHelper.MetricValue(Assert.Single(d));
    }

    [Theory]
    // switch statement: 1 + case 1 + case 2 (default not counted) = 3
    [InlineData("int M(int x) { switch (x) { case 1: return 1; case 2: return 2; default: return 0; } }", 3)]
    // switch expression, same shape: 1 + arm 1 + arm 2 (discard arm not counted) = 3
    [InlineData("int M(int x) => x switch { 1 => 1, 2 => 2, _ => 0 };", 3)]
    // (`case _:` is not valid C# in a switch statement - `_` would be an identifier - so the unguarded
    //  catch-all label is spelled `case var _:`). Same catch-all as default: 1 + case 1 = 2
    [InlineData("int M(int x) { switch (x) { case 1: return 1; case var _: return 0; } }", 2)]
    // a guarded `var` label is a real decision point: 1 + case 1 + (case var y when ...) = 3 ; default not counted
    [InlineData("int M(int x) { switch (x) { case 1: return 1; case var y when y > 5: return 2; default: return 0; } }", 3)]
    // a GUARDED discard arm is a real decision point: 1 + arm 1 + (_ when x > 5) = 3 ; final `_` not counted
    [InlineData("int M(int x) => x switch { 1 => 1, _ when x > 5 => 2, _ => 0 };", 3)]
    // `var` pattern without guard is also an unconditional catch-all: 1 + arm 1 = 2
    [InlineData("int M(int x) => x switch { 1 => 1, var other => 0 };", 2)]
    public async Task CatchAllBranch_IsNotADecisionPoint_InAnySwitchForm(string method, int expected)
    {
        Assert.Equal(expected, await CcAsync(method));
    }

    // ---- Convention (author decision 2026-12): every construct that creates a conditional control-flow branch counts +1.
    // Equivalent spellings of the same logic must therefore score the same. Negation (`not`) and unconditional paths do not count.

    [Theory]
    // `??=` is the assignment form of `??`
    [InlineData("string M(string s) { s ??= \"a\"; return s; }", "string M(string s) { s = s ?? \"a\"; return s; }", 2)]
    // pattern combinators `and` / `or` are the pattern forms of && / ||
    [InlineData("bool M(int x) => x is > 0 and < 10;", "bool M(int x) => x > 0 && x < 10;", 2)]
    [InlineData("bool M(int x) => x is 5 or 6;", "bool M(int x) => x == 5 || x == 6;", 2)]
    // a `when` guard is a conditional branch like `&&` in the equivalent if
    [InlineData("int M(object o) { switch (o) { case int y when y > 100: return 3; default: return 0; } }",
                "int M(object o) { if (o is int y && y > 100) return 3; return 0; }", 3)]
    [InlineData("int M(object o) => o switch { int y when y > 100 => 3, _ => 0 };",
                "int M(object o) { if (o is int y && y > 100) return 3; return 0; }", 3)]
    // exception filter
    [InlineData("void M() { try { } catch (Exception e) when (e != null) { } }",
                "void M() { try { } catch (Exception e) { if (e == null) throw; } }", 3)]
    public async Task EquivalentSpellings_ScoreTheSame(string method, string equivalent, int expected)
    {
        Assert.Equal(expected, await CcAsync(method));
        Assert.Equal(expected, await CcAsync(equivalent));
    }

    [Fact]
    public async Task NegationPattern_IsNotADecisionPoint()
    {
        Assert.Equal(1, await CcAsync("bool M(int x) => x is not 5;"));
    }

    [Fact]
    public async Task ExpressionBodiedProperty_IsAnalysedLikeAnAccessor()
    {
        // `int P => X ? 1 : 2;` is a getter; it must be measured exactly like `get { return X ? 1 : 2; }`.
        var expressionBodied = RoslynTestHelper.GetAnalyzerDiagnosticsAsync(
            "class C { bool X; int P => X ? 1 : 2; }", Analyzer());
        var accessorBodied = RoslynTestHelper.GetAnalyzerDiagnosticsAsync(
            "class C { bool X; int P { get { return X ? 1 : 2; } } }", Analyzer());
        Assert.Equal(2, RoslynTestHelper.MetricValue(Assert.Single(
            (await expressionBodied).Where(d => d.Id == DiagnosticIdentifiers.CyclomaticComplexity))));
        Assert.Equal(2, RoslynTestHelper.MetricValue(Assert.Single(
            (await accessorBodied).Where(d => d.Id == DiagnosticIdentifiers.CyclomaticComplexity))));
    }
}

