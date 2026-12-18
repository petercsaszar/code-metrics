#pragma warning disable RS2008 // test-only descriptor, no release tracking needed
using System.Collections.Immutable;
using CodeMetricsAnalyzer.Analyzers.BaseAnalyzers;
using CodeMetricsAnalyzer.Analyzers.Configurations;
using CodeMetricsAnalyzer.Analyzers.Measurements;
using CodeMetricsAnalyzer.Analyzers.Tests.Helpers;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using Microsoft.CodeAnalysis.Diagnostics;
using Xunit;

namespace CodeMetricsAnalyzer.Analyzers.Tests.Regression;

/// <summary>
/// Structured metrics export (v1.2.0): every entity/metric is exported independently of thresholds, with an explicit
/// status (Value incl. valid zero / NotApplicable / Failed). Expected values are hand-derived from the metric definitions.
/// Entity ids follow the standard Roslyn documentation-comment-ID grammar (ECMA-334 annex D.4).
/// </summary>
public class MetricsExportTests
{
    private static MetricMeasurement Get(IReadOnlyList<MetricMeasurement> all, string entityId, string metric) =>
        Assert.Single(all, m => m.Entity.Id == entityId && m.Metric == metric);

    private const string Source =
        "class C { int _f; void A() { _f++; } void B() { _f--; } int Add(int a, int b) => a + b; }";

    [Fact]
    public async Task EveryMetricIsExportedEvenWhenNoThresholdIsExceeded()
    {
        var (m, diagnostics) = await RoslynTestHelper.MeasureAsync(Source);

        Assert.Empty(diagnostics); // default thresholds: nothing reported ...

        // ... but every value is exported. Hand values: CC(A)=CC(B)=CC(Add)=1; FPC(Add)=2, others 0.
        foreach (var id in new[] { "M:C.A", "M:C.B", "M:C.Add(System.Int32,System.Int32)" })
        {
            Assert.Equal(MeasurementStatus.Value, Get(m, id, MetricNames.CyclomaticComplexity).Status);
            Assert.Equal(1, Get(m, id, MetricNames.CyclomaticComplexity).Value);
        }
        Assert.Equal(2, Get(m, "M:C.Add(System.Int32,System.Int32)", MetricNames.ParameterCount).Value);
        Assert.Equal(0, Get(m, "M:C.A", MetricNames.ParameterCount).Value);
    }

    [Fact]
    public async Task ZeroIsAValidValue_NotMissingAndNotNotApplicable()
    {
        var (m, _) = await RoslynTestHelper.MeasureAsync(Source);

        var bumpy = Get(m, "M:C.A", MetricNames.BumpyRoad);   // no nesting at all => score 0
        Assert.Equal(MeasurementStatus.Value, bumpy.Status);
        Assert.Equal(0, bumpy.Value);
        Assert.Equal(0, bumpy.Attributes!["bump_count"]);

        var expressionBodied = Get(m, "M:C.Add(System.Int32,System.Int32)", MetricNames.BumpyRoad);
        Assert.Equal(MeasurementStatus.Value, expressionBodied.Status);
        Assert.Equal(0, expressionBodied.Value);

        var coupling = Get(m, "T:C", MetricNames.ClassCoupling); // only `int` => coupled to nothing
        Assert.Equal(MeasurementStatus.Value, coupling.Status);
        Assert.Equal(0, coupling.Value);
    }

    [Fact]
    public async Task ClassLevelValuesAndPolicyInputsAreExported()
    {
        var (m, _) = await RoslynTestHelper.MeasureAsync(Source);

        // Hand: methods {A,B,Add}, member {_f}. A and B share _f, Add touches nothing => 2 components.
        var lcom4 = Get(m, "T:C", MetricNames.Lcom4);
        Assert.Equal(2, lcom4.Value);
        Assert.Equal(3, lcom4.Attributes!["method_count"]);
        Assert.Equal(1, lcom4.Attributes["member_count"]);
        Assert.Equal(1, lcom4.Attributes["eligible"]);

        // Hand: a = 1 + 1 + 0 = 2, k = 3, l = 1 => (2 - 3) / (1 - 3) = 0.5
        Assert.Equal(0.5, Get(m, "T:C", MetricNames.Lcom5).Value, 12);
    }

    [Fact]
    public async Task SmallClassesAreMeasuredAndMarkedNotEligible_NotDropped()
    {
        // Default policy needs >= 2 methods; this class has 1 method and 1 field.
        var (m, diagnostics) = await RoslynTestHelper.MeasureAsync("class S { int _f; void Only() { _f++; } }");

        var lcom4 = Get(m, "T:S", MetricNames.Lcom4);
        Assert.Equal(MeasurementStatus.Value, lcom4.Status);
        Assert.Equal(1, lcom4.Value);               // one method => one component
        Assert.Equal(0, lcom4.Attributes!["eligible"]);

        var lcom5 = Get(m, "T:S", MetricNames.Lcom5); // (a - k l)/(l - k l) with k = 1 is 0/0
        Assert.Equal(MeasurementStatus.NotApplicable, lcom5.Status);
        Assert.Equal("single_method", lcom5.Reason);

        Assert.DoesNotContain(diagnostics, d => d.Id is "CMA0003" or "CMA0004");
    }

    [Fact]
    public async Task NotApplicableReasonsAreExplicit()
    {
        var (m, _) = await RoslynTestHelper.MeasureAsync(
            "abstract class A { public abstract int M(int x, int y); } class S { static void X() { } public int P { get; set; } public int Q => 1; }");

        // abstract method: no executable body, but it has parameters
        Assert.Equal("no_body", Get(m, "M:A.M(System.Int32,System.Int32)", MetricNames.CyclomaticComplexity).Reason);
        Assert.Equal(MeasurementStatus.NotApplicable, Get(m, "M:A.M(System.Int32,System.Int32)", MetricNames.MaintainabilityIndex).Status);
        Assert.Equal(2, Get(m, "M:A.M(System.Int32,System.Int32)", MetricNames.ParameterCount).Value);

        // class with only a static method: no instance method => no cohesion value
        Assert.Equal("no_instance_methods", Get(m, "T:S", MetricNames.Lcom4).Reason);
        Assert.Equal("no_instance_methods", Get(m, "T:S", MetricNames.Lcom5).Reason);

        // auto-property accessors are body-less; the property declaration itself is a container, not an entity
        var getter = m.Where(x => x.Metric == MetricNames.CyclomaticComplexity && x.Entity.Kind == "accessor" && x.Entity.Name == "get_P").ToList();
        Assert.Single(getter);
        Assert.Equal("bodyless_accessor", getter[0].Reason);
        Assert.DoesNotContain(m, x => x.Entity.Kind == "property" && x.Entity.Name == "P");

        // expression-bodied property is its own entity with a value
        var q = Assert.Single(m, x => x.Metric == MetricNames.CyclomaticComplexity && x.Entity.Kind == "property" && x.Entity.Name == "Q");
        Assert.Equal(1, q.Value);
        Assert.Equal("out_of_scope", Assert.Single(m, x => x.Metric == MetricNames.ParameterCount && x.Entity.Name == "Q").Reason);
    }

    [Fact]
    public async Task EntityIdsAreUniqueAndFollowDocumentationCommentIds()
    {
        var (m, _) = await RoslynTestHelper.MeasureAsync(
            "namespace N { class C<T> { void M(int a) { } void M(string a) { } void G<U>(U u) { } public C(int x) { } class Inner { void M() { } } } }");

        var ids = m.Where(x => x.Metric == MetricNames.CyclomaticComplexity).Select(x => x.Entity.Id).ToList();
        Assert.Equal(ids.Count, ids.Distinct().Count());
        Assert.Contains("M:N.C`1.M(System.Int32)", ids);
        Assert.Contains("M:N.C`1.M(System.String)", ids);
        Assert.Contains("M:N.C`1.G``1(``0)", ids);
        Assert.Contains("M:N.C`1.#ctor(System.Int32)", ids);
        Assert.Contains("M:N.C`1.Inner.M", ids);
        Assert.Contains("T:N.C`1", m.Select(x => x.Entity.Id));
        Assert.Contains("T:N.C`1.Inner", m.Select(x => x.Entity.Id));
    }

    [Fact]
    public async Task PartialTypeIsOneEntityAndIdentityIsIndependentOfFileLocation()
    {
        var (a, _) = await RoslynTestHelper.MeasureAsync(new[]
        {
            ("/p/A.cs", "partial class W { int _a; void X() { _a++; } }"),
            ("/p/B.cs", "partial class W { int _b; void Y() { _b++; } }"),
        });
        var (b, _) = await RoslynTestHelper.MeasureAsync(new[]
        {
            ("/other/Z1.cs", "\n\n\npartial class W { int _a; void X() { _a++; } }"),
            ("/other/Z2.cs", "partial class W { int _b; void Y() { _b++; } }"),
        });

        Assert.Single(a, x => x.Entity.Id == "T:W" && x.Metric == MetricNames.Lcom4);
        Assert.Equal(2, Get(a, "T:W", MetricNames.Lcom4).Value);          // X and Y share nothing
        Assert.Equal(a.Select(x => (x.Entity.Id, x.Metric)), b.Select(x => (x.Entity.Id, x.Metric)));
        Assert.NotEqual(Get(a, "M:W.X", MetricNames.CyclomaticComplexity).Entity.FilePath,
                        Get(b, "M:W.X", MetricNames.CyclomaticComplexity).Entity.FilePath); // location is revision-specific
    }

    [Fact]
    public async Task ClassCouplingExportDistinguishesUnresolvedExternalAndProjectTypes()
    {
        // Hand: Local (project), List<Local> (external; Local already counted), Missing (unresolved), int ignored.
        var (m, _) = await RoslynTestHelper.MeasureAsync(
            "class Local { } class C { System.Collections.Generic.List<Local> a; Missing b; int c; }");

        var coupling = Get(m, "T:C", MetricNames.ClassCoupling);
        Assert.Equal(3, coupling.Value);
        Assert.Equal(1, coupling.Attributes!["unresolved_types"]);
        Assert.Equal(1, coupling.Attributes["external_types"]);
        Assert.Equal(1, coupling.Attributes["project_types"]);
    }

    [Fact]
    public async Task BumpyRoadExportsTheUncappedScoreSoSaturationCanBeQuantified()
    {
        // One region: if(b) depth 2 -> 1; if(c) depth 3 -> 2; 100 statements at depth 3 -> 2 each => area 203, n = 1.
        var body = string.Join("\n", Enumerable.Range(0, 100).Select(i => "System.Console.WriteLine(" + i + ");"));
        var (m, _) = await RoslynTestHelper.MeasureAsync(
            "class C { void M(bool a, bool b, bool c) { if (a) { if (b) { if (c) {\n" + body + "\n} } } } }");

        var bumpy = Get(m, "M:C.M(System.Boolean,System.Boolean,System.Boolean)", MetricNames.BumpyRoad);
        Assert.Equal(10, bumpy.Value);                                        // capped
        Assert.Equal(203, bumpy.Attributes!["bump_area"]);
        Assert.Equal(1, bumpy.Attributes["bump_count"]);
        Assert.Equal(203 / 189.0 * 10, bumpy.Attributes["raw_score"], 9);      // 10.7407...
    }

    [Fact]
    public async Task MaintainabilityIndexExportsItsInputs()
    {
        var (m, _) = await RoslynTestHelper.MeasureAsync("class C { int M(int x) { if (x > 0) { return 1; } return 2; } }");
        var mi = Get(m, "M:C.M(System.Int32)", MetricNames.MaintainabilityIndex);
        Assert.Equal(2, mi.Attributes!["cyclomatic_complexity"]);
        Assert.True(mi.Attributes["logical_loc"] > 0);
        Assert.True(mi.Attributes["halstead_volume"] > 0);
        // Value is the clamped form of the exported unclamped value.
        Assert.Equal(Math.Max(0, mi.Attributes["mi_unclamped"]), mi.Value, 12);
        // Independent re-derivation of the published formula from the exported inputs.
        double expected = Math.Max(0, (171 - 5.2 * Math.Log(mi.Attributes["halstead_volume"]) - 0.23 * 2
                                       - 16.2 * Math.Log(mi.Attributes["logical_loc"])) / 171 * 100);
        Assert.Equal(expected, mi.Value, 9);
    }

    [Fact]
    public async Task DiagnosticsAreIdenticalWithAndWithoutTheSink()
    {
        var cfg = new AnalyzerConfiguration
        {
            CyclomaticComplexityAnalysis = new CyclomaticComplexityAnalysisConfiguration { MaximumComplexity = 1 },
            FunctionParameterCountAnalysis = new FunctionParameterCountAnalysisConfiguration { ParameterCountThreshold = 0 },
        };
        const string src = "class C { int M(int a, bool b) { return b ? a : 0; } void N(int z) { } }";

        var (_, withSink) = await RoslynTestHelper.MeasureAsync(src, cfg);
        var plain = (await RoslynTestHelper.GetAnalyzerDiagnosticsAsync(src, new CyclomaticComplexityAnalyzer(cfg)))
            .AddRange(await RoslynTestHelper.GetAnalyzerDiagnosticsAsync(src, new FunctionParameterCountAnalyzer(cfg)));

        string Key(Diagnostic d) => d.Id + "|" + d.GetMessage(System.Globalization.CultureInfo.InvariantCulture);
        Assert.Equal(
            plain.Select(Key).OrderBy(x => x),
            withSink.Where(d => d.Id is "CMA0006" or "CMA0002").Select(Key).OrderBy(x => x));
    }

    [Fact]
    public async Task AnAnalyzerFailureIsRecordedAsFailed_NotSilentlyDropped()
    {
        var collector = new MetricsCollector();
        var analyzer = new ThrowingAnalyzer(collector);
        var compilation = RoslynTestHelper.CreateCompilation("class C { void M() { } }");
        await compilation.WithAnalyzers(ImmutableArray.Create<DiagnosticAnalyzer>(analyzer)).GetAnalyzerDiagnosticsAsync();

        var failed = Assert.Single(collector.Snapshot());
        Assert.Equal(MeasurementStatus.Failed, failed.Status);
        Assert.Equal("InvalidOperationException", failed.Reason);
        Assert.Equal("M:C.M", failed.Entity.Id);
    }

    private sealed class ThrowingAnalyzer : MethodAnalyzer
    {
        public ThrowingAnalyzer(IMetricsSink sink) : base(new AnalyzerConfiguration(), sink) { }
        protected override string MetricName => "throwing";
        protected override string MetricDiagnosticId => "CMA9999";
        private static readonly DiagnosticDescriptor Rule =
            new("CMA9999", "t", "t", "t", DiagnosticSeverity.Warning, true); // test-only rule
        public override ImmutableArray<DiagnosticDescriptor> SupportedDiagnostics => ImmutableArray.Create(Rule);
        protected override void AnalyzeMethod(SyntaxNodeAnalysisContext context) => throw new InvalidOperationException("boom");
    }
}
