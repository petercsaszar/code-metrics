using CodeMetricsAnalyzer.ResultExporter.DTOs;

namespace CodeMetricsAnalyzer.ResultExporter;

public class ResultExporterArguments
{
    // public string CodeMetrics { get; set; }
    public required List<ProjectDiagnosticsDto> ProjectDiagnostics { get; set; }
    public string? HistoryDirectory { get; set; }
    public string? SolutionDirectory { get; set; }

    /// <summary>Version of the analyzer tool that produced the results (recorded in the XML export).</summary>
    public string? AnalyzerVersion { get; set; }

    /// <summary>
    /// Effective analyzer configuration: section name -> (setting name -> invariant-culture value).
    /// Recorded in the XML export so downstream tools use the thresholds the analyzer actually applied.
    /// </summary>
    public IReadOnlyDictionary<string, IReadOnlyDictionary<string, string>>? Configuration { get; set; }
}
