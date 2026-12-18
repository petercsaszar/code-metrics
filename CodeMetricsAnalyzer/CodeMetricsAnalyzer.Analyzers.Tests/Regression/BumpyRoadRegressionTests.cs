using CodeMetricsAnalyzer.Analyzers.Configurations;
using CodeMetricsAnalyzer.Analyzers.Diagnostics;
using CodeMetricsAnalyzer.Analyzers.Tests.Helpers;
using Xunit;

namespace CodeMetricsAnalyzer.Analyzers.Tests.Regression;

/// <summary>
/// Regression tests for the Bumpy Road defects (METRIC_VALIDATION.md M5, M6).
///
/// Model used to derive every expected value (taken from the analyser's documented design):
///   depth(control statement) = 1 + number of enclosing control statements (if/for/foreach/while/do/switch/try-block);
///   depth(other statement)   = depth of the construct that contains it;
///   a bump region = an outermost control statement with depth >= 2 together with every statement inside it of depth >= 2;
///   area(region)  = sum over its statements of (depth - 1);
///   score         = min(10, 10 * (sum of areas) * (1 + ln(#regions)) / 189).
/// The score is printed with two decimals, so assertions use a 0.006 tolerance.
/// </summary>
public class BumpyRoadRegressionTests
{
    private static BumpyRoadAnalyzer Analyzer() => new(new AnalyzerConfiguration
    { BumpyRoadAnalysis = new BumpyRoadAnalysisConfiguration { BumpynessThreshold = 0 } });

    private static async Task<double?> ScoreAsync(string method)
    {
        var source = "using System; class K { " + method + " }";
        var d = (await RoslynTestHelper.GetAnalyzerDiagnosticsAsync(source, Analyzer()))
            .Where(x => x.Id == DiagnosticIdentifiers.BumpyRoad).ToList();
        return d.Count == 0 ? null : RoslynTestHelper.MetricValue(Assert.Single(d));
    }

    private static void AssertScore(double expected, double? actual)
    {
        Assert.NotNull(actual);
        Assert.InRange(actual!.Value, expected - 0.006, expected + 0.006);
    }

    // ---- controls: conventional one-statement-per-line formatting (must be unchanged by any fix) ----

    [Fact]
    public async Task Control_DeepNesting_AreaNine()
    {
        // if(d1) if(d2) for(d3) if(d4) WL(d4): region from the d2 `if` = (2-1)+(3-1)+(4-1)+(4-1)... see below
        // statements with depth>=2: if(b)=2, for=3, if(i)=4, WriteLine=4 -> area = 1+2+3+3 = 9 -> 10*9/189
        const string m = @"void M(int a, int b, int c)
{
    if (a > 0)
    {
        if (b > 0)
        {
            for (int i = 0; i < c; i++)
            {
                if (i > 1)
                {
                    Console.WriteLine(i);
                }
            }
        }
    }
}";
        AssertScore(10.0 * 9 / 189, await ScoreAsync(m));
    }

    [Fact]
    public async Task Control_TwoSiblingRegions_LogPenaltyApplied()
    {
        // two regions, each (if d2 + WriteLine d2) = area 2 -> total 4 * (1 + ln 2) -> 10 * that / 189
        const string m = @"void M(int a, int b)
{
    if (a > 0)
    {
        if (b > 0)
        {
            Console.WriteLine(1);
        }
        if (b > 1)
        {
            Console.WriteLine(2);
        }
    }
}";
        AssertScore(10.0 * 4 * (1 + Math.Log(2)) / 189, await ScoreAsync(m));
    }

    // ---- M5: the score of the same code must not depend on how statements are laid out on lines ----

    public static IEnumerable<object[]> SameCodeDifferentLayouts() => new[]
    {
        // expanded
        new object[] { @"void M(int a, int b)
{
    if (a > 0)
    {
        if (b > 0)
        {
            Console.WriteLine(a);
            Console.WriteLine(b);
        }
    }
}" },
        // inner statements packed on one line
        new object[] { @"void M(int a, int b)
{
    if (a > 0)
    {
        if (b > 0) { Console.WriteLine(a); Console.WriteLine(b); }
    }
}" },
        // whole body on one line
        new object[] { "void M(int a, int b) { if (a > 0) { if (b > 0) { Console.WriteLine(a); Console.WriteLine(b); } } }" },
        // one statement split over several lines
        new object[] { @"void M(int a, int b)
{
    if (a > 0)
    {
        if (b > 0)
        {
            Console.WriteLine(
                a);
            Console.WriteLine(b);
        }
    }
}" },
    };

    [Theory]
    [MemberData(nameof(SameCodeDifferentLayouts))]
    public async Task SameLogicalCode_GivesSameScoreRegardlessOfLineLayout(string method)
    {
        // Statements with depth >= 2 inside the region: if(b)=2, WriteLine(a)=2, WriteLine(b)=2 -> area 3 -> 10*3/189
        AssertScore(10.0 * 3 / 189, await ScoreAsync(method));
    }

    // ---- M6: nesting inside block-structured, non-branching statements must stay visible ----

    private const string Core = @"if (a > 0)
        {
            if (b > 0)
            {
                Console.WriteLine(a);
            }
        }";

    [Theory]
    [InlineData("")]
    [InlineData("lock (this) {{ {0} }}")]
    [InlineData("using (var d = new System.IO.MemoryStream()) {{ {0} }}")]
    [InlineData("checked {{ {0} }}")]
    [InlineData("L: {0}")]
    public async Task WrappingStatementsInLockUsingCheckedLabel_DoesNotChangeScore(string wrapper)
    {
        // Core: if(a)=1, if(b)=2, WriteLine=2 -> region area (2-1)+(2-1)=2 -> 10*2/189 ; wrapper adds no control depth.
        var body = wrapper.Length == 0 ? Core : string.Format(wrapper, Core);
        var method = "void M(int a, int b)\n{\n    " + body + "\n}";
        AssertScore(10.0 * 2 / 189, await ScoreAsync(method));
    }
}
