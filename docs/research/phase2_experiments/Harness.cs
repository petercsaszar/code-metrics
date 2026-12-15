using System.Collections.Immutable;
using CodeMetricsAnalyzer.Analyzers;
using CodeMetricsAnalyzer.Analyzers.Configurations;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.Diagnostics;

// Phase-2 metric-validation experiments (read-only research harness; not part of the solution).
// All thresholds are set to "emit everything" (AllZero) so that raw metric values become visible.
public static class H
{
    static readonly List<MetadataReference> Refs =
        ((string)AppContext.GetData("TRUSTED_PLATFORM_ASSEMBLIES")!).Split(Path.PathSeparator)
        .Select(p => (MetadataReference)MetadataReference.CreateFromFile(p)).ToList();

    public static AnalyzerConfiguration AllZero(int minMethods = 2, int minMembers = 1)
    {
        var c = new AnalyzerConfiguration();
        c.BumpyRoadAnalysis.BumpynessThreshold = -1;
        c.FunctionParameterCountAnalysis.ParameterCountThreshold = -1;
        c.LCOM4Analysis.CohesionThreshold = -1; c.LCOM4Analysis.MinimumMethodCount = minMethods; c.LCOM4Analysis.MinimumMemberCount = minMembers;
        c.LCOM5Analysis.CohesionThreshold = -1; c.LCOM5Analysis.MinimumMethodCount = minMethods; c.LCOM5Analysis.MinimumMemberCount = minMembers;
        c.MaintainabilityIndexAnalysis.MinimumMaintainabilityIndex = 101;
        c.CyclomaticComplexityAnalysis.MaximumComplexity = -1;
        c.ClassCouplingAnalysis.MaximumClassCoupling = -1;
        return c;
    }

    // sources: (path, text)
    public static void Run(string title, (string path, string text)[] sources, string[] only = null, AnalyzerConfiguration cfg = null, bool allowErrors = false)
    {
        Console.WriteLine($"\n### {title}");
        var trees = sources.Select(s => CSharpSyntaxTree.ParseText(s.text, path: s.path)).ToArray();
        var comp = CSharpCompilation.Create("T", trees, Refs, new CSharpCompilationOptions(OutputKind.DynamicallyLinkedLibrary));
        var errs = comp.GetDiagnostics().Where(d => d.Severity == DiagnosticSeverity.Error).ToList();
        if (errs.Count > 0 && !allowErrors) { Console.WriteLine("  COMPILE ERRORS: " + string.Join("; ", errs.Take(3).Select(e => e.GetMessage()))); }
        if (errs.Count > 0 && allowErrors) Console.WriteLine($"  (compilation has {errs.Count} errors, analysis continues)");
        var analyzers = AnalyzerFactory.CreateAnalyzers(cfg ?? AllZero());
        var cwa = comp.WithAnalyzers(analyzers);
        var diags = cwa.GetAnalyzerDiagnosticsAsync().Result
            .Where(d => only == null || only.Contains(d.Id))
            .OrderBy(d => d.Id).ThenBy(d => d.Location.GetLineSpan().StartLinePosition.Line);
        int n = 0;
        foreach (var d in diags) { Console.WriteLine($"  {d.Id} L{d.Location.GetLineSpan().StartLinePosition.Line + 1}: {d.GetMessage()}"); n++; }
        if (n == 0) Console.WriteLine("  (no diagnostics)");
    }
    // Single-file helper: prepends "using System;" so snippets may use Console etc. (line numbers are +1).
    public static void One(string title, string src, string[] only = null, AnalyzerConfiguration cfg = null, bool allowErrors = false)
        => Run(title, new[] { ("/t/a.cs", "using System;" + src) }, only, cfg, allowErrors);
}
