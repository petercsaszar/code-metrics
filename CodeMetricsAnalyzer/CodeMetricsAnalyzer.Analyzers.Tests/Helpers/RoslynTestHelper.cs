using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using Microsoft.CodeAnalysis.Diagnostics;
using Microsoft.CodeAnalysis.Operations;
using System.Collections.Immutable;

namespace CodeMetricsAnalyzer.Analyzers.Tests.Helpers;

internal static class RoslynTestHelper
{
    private static readonly IReadOnlyList<MetadataReference> CommonReferences =
        AppDomain.CurrentDomain.GetAssemblies()
            .Where(a => !a.IsDynamic && !string.IsNullOrWhiteSpace(a.Location))
            .Select(a => MetadataReference.CreateFromFile(a.Location))
            .Cast<MetadataReference>()
            .ToList();

    public static CSharpCompilation CreateCompilation(string source)
    {
        var tree = CSharpSyntaxTree.ParseText(source);
        return CSharpCompilation.Create(
            "TestAssembly",
            new[] { tree },
            CommonReferences,
            new CSharpCompilationOptions(OutputKind.DynamicallyLinkedLibrary));
    }

    /// <summary>
    /// Returns the root IOperation for the first method in <paramref name="source"/>,
    /// using the same fallback chain as MethodAnalyzer.GetMemberOperation.
    /// </summary>
    public static (IOperation? rootOp, MethodDeclarationSyntax methodNode) GetFirstMethodOperation(string source)
    {
        var compilation = CreateCompilation(source);
        var tree = compilation.SyntaxTrees.First();
        var model = compilation.GetSemanticModel(tree);
        var method = tree.GetRoot().DescendantNodes()
            .OfType<MethodDeclarationSyntax>().First();

        var bodyOp = model.GetOperation(method, CancellationToken.None) as IMethodBodyOperation;
        IOperation? rootOp = bodyOp?.BlockBody ?? (IOperation?)bodyOp?.ExpressionBody;

        if (rootOp == null && method.Body != null)
            rootOp = model.GetOperation(method.Body, CancellationToken.None);
        if (rootOp == null && method.ExpressionBody?.Expression != null)
            rootOp = model.GetOperation(method.ExpressionBody.Expression, CancellationToken.None);

        return (rootOp, method);
    }

    public static async Task<ImmutableArray<Diagnostic>> GetAnalyzerDiagnosticsAsync(
        string source,
        DiagnosticAnalyzer analyzer)
    {
        var compilation = CreateCompilation(source);
        var compilationWithAnalyzers = compilation.WithAnalyzers(
            ImmutableArray.Create(analyzer));
        return await compilationWithAnalyzers.GetAnalyzerDiagnosticsAsync();
    }

    /// <summary>
    /// Multi-file variant: every file gets an explicit path so that partial types,
    /// generated-code naming rules and path-dependent behaviour can be exercised.
    /// </summary>
    public static async Task<ImmutableArray<Diagnostic>> GetAnalyzerDiagnosticsAsync(
        IReadOnlyList<(string Path, string Source)> files,
        DiagnosticAnalyzer analyzer)
    {
        var trees = files
            .Select(f => CSharpSyntaxTree.ParseText(f.Source, path: f.Path))
            .ToArray();
        var compilation = CSharpCompilation.Create(
            "TestAssembly",
            trees,
            CommonReferences,
            new CSharpCompilationOptions(OutputKind.DynamicallyLinkedLibrary));
        var compilationWithAnalyzers = compilation.WithAnalyzers(ImmutableArray.Create(analyzer));
        return await compilationWithAnalyzers.GetAnalyzerDiagnosticsAsync();
    }

    /// <summary>
    /// Runs ALL seven analyzers with a metrics sink attached and returns the structured measurements
    /// (every entity and metric, independent of thresholds) plus the diagnostics that were reported.
    /// </summary>
    public static async Task<(IReadOnlyList<CodeMetricsAnalyzer.Analyzers.Measurements.MetricMeasurement> Measurements, ImmutableArray<Diagnostic> Diagnostics)>
        MeasureAsync(IReadOnlyList<(string Path, string Source)> files, CodeMetricsAnalyzer.Analyzers.Configurations.AnalyzerConfiguration? config = null)
    {
        var collector = new CodeMetricsAnalyzer.Analyzers.Measurements.MetricsCollector();
        var analyzers = CodeMetricsAnalyzer.Analyzers.AnalyzerFactory.CreateAnalyzers(
            config ?? new CodeMetricsAnalyzer.Analyzers.Configurations.AnalyzerConfiguration(), collector);
        var trees = files.Select(f => CSharpSyntaxTree.ParseText(f.Source, path: f.Path)).ToArray();
        var compilation = CSharpCompilation.Create("TestAssembly", trees, CommonReferences,
            new CSharpCompilationOptions(OutputKind.DynamicallyLinkedLibrary));
        var diagnostics = await compilation.WithAnalyzers(analyzers).GetAnalyzerDiagnosticsAsync();
        return (collector.Snapshot(), diagnostics);
    }

    public static Task<(IReadOnlyList<CodeMetricsAnalyzer.Analyzers.Measurements.MetricMeasurement> Measurements, ImmutableArray<Diagnostic> Diagnostics)>
        MeasureAsync(string source, CodeMetricsAnalyzer.Analyzers.Configurations.AnalyzerConfiguration? config = null)
        => MeasureAsync(new[] { ("/proj/Test.cs", source) }, config);

    /// <summary>
    /// Extracts the numeric metric value from a diagnostic message such as
    /// "... (6 components)", "... (0.75)" or "... value (12)".
    /// </summary>
    public static double MetricValue(Diagnostic diagnostic)
    {
        var match = System.Text.RegularExpressions.Regex.Match(
            diagnostic.GetMessage(System.Globalization.CultureInfo.InvariantCulture),
            @"\((-?\d+(?:\.\d+)?)(?: components)?\)");
        if (!match.Success)
            throw new InvalidOperationException("No metric value in: " + diagnostic.GetMessage());
        return double.Parse(match.Groups[1].Value, System.Globalization.CultureInfo.InvariantCulture);
    }
}
