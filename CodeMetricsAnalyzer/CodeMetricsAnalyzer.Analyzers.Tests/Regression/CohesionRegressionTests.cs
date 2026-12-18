using CodeMetricsAnalyzer.Analyzers.Configurations;
using CodeMetricsAnalyzer.Analyzers.Diagnostics;
using CodeMetricsAnalyzer.Analyzers.Tests.Helpers;
using Xunit;

namespace CodeMetricsAnalyzer.Analyzers.Tests.Regression;

/// <summary>
/// Regression tests for the Phase 2 LCOM4/LCOM5 defects (METRIC_VALIDATION.md M1, M2).
/// Every expected value below is derived by hand from the metric definition
/// (LCOM4 = connected components of the UNDIRECTED method graph; LCOM5 = (a - k*l)/(l - k*l)),
/// not by running the analyzer.
/// </summary>
public class CohesionRegressionTests
{
    private static LCOM4Analyzer Lcom4() => new(new AnalyzerConfiguration
    {
        // threshold 0 => every analysed class is reported, so the exact value can be asserted
        LCOM4Analysis = new LCOM4AnalysisConfiguration { CohesionThreshold = 0, MinimumMethodCount = 2, MinimumMemberCount = 1 }
    });

    private static LCOM5Analyzer Lcom5() => new(new AnalyzerConfiguration
    {
        LCOM5Analysis = new LCOM5AnalysisConfiguration { CohesionThreshold = -1, MinimumMethodCount = 2, MinimumMemberCount = 1 }
    });

    private static async Task<double?> Lcom4ValueAsync(string source)
    {
        var d = (await RoslynTestHelper.GetAnalyzerDiagnosticsAsync(source, Lcom4()))
            .Where(x => x.Id == DiagnosticIdentifiers.LCOM4).ToList();
        Assert.True(d.Count <= 1, "LCOM4 must be reported at most once per type");
        return d.Count == 0 ? null : RoslynTestHelper.MetricValue(d[0]);
    }

    private static async Task<double?> Lcom5ValueAsync(string source)
    {
        var d = (await RoslynTestHelper.GetAnalyzerDiagnosticsAsync(source, Lcom5()))
            .Where(x => x.Id == DiagnosticIdentifiers.LCOM5).ToList();
        Assert.True(d.Count <= 1, "LCOM5 must be reported at most once per type");
        return d.Count == 0 ? null : RoslynTestHelper.MetricValue(d[0]);
    }

    private static IEnumerable<T[]> Permutations<T>(T[] items)
    {
        if (items.Length <= 1) { yield return items; yield break; }
        for (int i = 0; i < items.Length; i++)
        {
            var rest = items.Where((_, j) => j != i).ToArray();
            foreach (var p in Permutations(rest))
                yield return new[] { items[i] }.Concat(p).ToArray();
        }
    }

    // ---- M1: LCOM4 must not depend on declaration order -------------------------------

    // Method bodies by label; each theory case is a permutation label such as "BADC" (the declaration order).
    private static readonly Dictionary<char, string> CallPairMethods = new()
    {
        ['A'] = "public void A() { B(); }", ['B'] = "public void B() { }",
        ['C'] = "public void C() { D(); }", ['D'] = "public void D() { }",
    };
    private static readonly Dictionary<char, string> StarMethods = new()
    {
        ['H'] = "public void Hub() { L1(); L2(); L3(); }", ['1'] = "public void L1() { }",
        ['2'] = "public void L2() { }", ['3'] = "public void L3() { }",
    };
    private static readonly Dictionary<char, string> MixedMethods = new()
    {
        ['P'] = "public void P() { _x = 1; }", ['Q'] = "public void Q() { _x = 2; R(); }", ['R'] = "public void R() { }",
    };

    private static IEnumerable<object[]> Orders(string letters) =>
        Permutations(letters.ToCharArray()).Select(p => new object[] { new string(p) });

    private static string InOrder(Dictionary<char, string> methods, string order) =>
        string.Join(" ", order.Select(c => methods[c]));

    public static IEnumerable<object[]> CallPairsOrders() => Orders("ABCD");
    public static IEnumerable<object[]> StarOrders() => Orders("H123");
    public static IEnumerable<object[]> MixedOrders() => Orders("PQR");

    [Theory]
    [MemberData(nameof(CallPairsOrders))]
    public async Task Lcom4_TwoIndependentCallPairs_IsTwoInEveryDeclarationOrder(string order)
    {
        // Graph: A-B and C-D, no shared members -> exactly 2 connected components.
        Assert.Equal(2, await Lcom4ValueAsync("class K { private int _unused; " + InOrder(CallPairMethods, order) + " }"));
    }

    [Theory]
    [MemberData(nameof(StarOrders))]
    public async Task Lcom4_CallStar_IsOneInEveryDeclarationOrder(string order)
    {
        // Hub is connected to all three leaves -> a single component.
        Assert.Equal(1, await Lcom4ValueAsync("class K { private int _unused; " + InOrder(StarMethods, order) + " }"));
    }

    [Theory]
    [MemberData(nameof(MixedOrders))]
    public async Task Lcom4_SharedFieldPlusCall_IsOneInEveryDeclarationOrder(string order)
    {
        // P-Q share _x, Q calls R -> one component.
        Assert.Equal(1, await Lcom4ValueAsync("class K { private int _x; " + InOrder(MixedMethods, order) + " }"));
    }

    // ---- M2: compiler-generated members must not count ---------------------------------

    private const string RecordBody = "{ public int GetX() => X; public int GetY() => Y; }";

    [Theory]
    [InlineData("record P(int X, int Y) " + RecordBody)]
    [InlineData("readonly record struct P(int X, int Y) " + RecordBody)]
    [InlineData("class P { public int X { get; set; } public int Y { get; set; } public int GetX() => X; public int GetY() => Y; }")]
    public async Task Lcom4_ExplicitMethodsOnly_RecordsBehaveLikeEquivalentClass(string source)
    {
        // Two explicit methods, each touching a different member -> 2 components.
        // Synthesised record members (ToString, Equals, GetHashCode, PrintMembers, Clone, Deconstruct)
        // are not part of the author's design and must not add components.
        Assert.Equal(2, await Lcom4ValueAsync(source));
    }

    private const string RecordBody2 = "{ public int GetX() => X; public int GetXY() => X + Y; }";

    [Theory]
    [InlineData("record P(int X, int Y) " + RecordBody2)]
    [InlineData("readonly record struct P(int X, int Y) " + RecordBody2)]
    [InlineData("class P { public int X { get; set; } public int Y { get; set; } public int GetX() => X; public int GetXY() => X + Y; }")]
    public async Task Lcom5_ExplicitMethodsOnly_RecordsBehaveLikeEquivalentClass(string source)
    {
        // k = 2 methods, l = 2 attributes (X, Y), a = 1 (GetX->X) + 2 (GetXY->X,Y) = 3
        // LCOM5 = (3 - 2*2) / (2 - 2*2) = 0.5.  Synthesised members must not enter k or l
        // (with them a record class would give (3-27)/(3-27) = 1.0 and a record struct (3-16)/(2-16) = 0.93).
        Assert.Equal(0.5, await Lcom5ValueAsync(source));
    }

    [Theory]
    [InlineData("record P(int X, int Y);")]
    [InlineData("record struct P(int X, int Y);")]
    [InlineData("record P(int X, int Y) { public int GetX() => X; }")]
    public async Task Lcom4AndLcom5_RecordWithFewerThanTwoExplicitMethods_IsNotAnalysed(string source)
    {
        // 0 or 1 author-written methods is below the minimum method count (2).
        Assert.Null(await Lcom4ValueAsync(source));
        Assert.Null(await Lcom5ValueAsync(source));
    }
}
