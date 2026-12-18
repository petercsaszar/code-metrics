namespace CodeMetricsAnalyzer.ResultExporter.DTOs;

/// <summary>
/// Structured, threshold-independent metrics export (schema 1.0): one record per analysed entity with the value of
/// every applicable metric, an explicit status per metric and the compilation health of the project.
/// Serialised as snake_case JSON (see <see cref="MetricsJsonExporter"/>); documented in docs/research/DATA_DICTIONARY.md.
/// </summary>
public class MetricsExportDto
{
    public string SchemaVersion { get; set; } = "1.0";
    public string? AnalyzerVersion { get; set; }

    /// <summary>Effective configuration (section -> setting -> value), exactly what the analyzers used.</summary>
    public IReadOnlyDictionary<string, IReadOnlyDictionary<string, string>>? Configuration { get; set; }

    /// <summary>SHA-256 of the canonical (sorted) JSON of <see cref="Configuration"/>.</summary>
    public string? ConfigurationSha256 { get; set; }

    /// <summary>File name of the analysed solution/project (no directories).</summary>
    public string? Source { get; set; }

    public DateTime StartedUtc { get; set; }
    public DateTime FinishedUtc { get; set; }
    public double DurationSeconds { get; set; }

    /// <summary>complete | partial | failed. "complete" means every project compiled without errors and no measurement failed.</summary>
    public string Status { get; set; } = "complete";

    /// <summary>Set when the whole run failed (workspace could not be opened, unexpected exception).</summary>
    public string? Failure { get; set; }

    public List<string> WorkspaceDiagnostics { get; set; } = new();
    public List<ProjectMetricsDto> Projects { get; set; } = new();
}

public class ProjectMetricsDto
{
    public required string Name { get; set; }

    /// <summary>Project file path relative to the solution directory.</summary>
    public string? Path { get; set; }

    /// <summary>complete | partial | failed</summary>
    public string Status { get; set; } = "complete";

    public string? Failure { get; set; }
    public CompilationHealthDto? Compilation { get; set; }
    public MeasurementSummaryDto Summary { get; set; } = new();
    public List<EntityMetricsDto> Entities { get; set; } = new();
}

public class CompilationHealthDto
{
    public int Errors { get; set; }
    public int Warnings { get; set; }
    public int SourceFiles { get; set; }

    /// <summary>Compiler error id -> count (e.g. CS0246 missing type: references/packages not resolved).</summary>
    public SortedDictionary<string, int> ErrorIds { get; set; } = new();

    /// <summary>First error locations (capped) so entities in affected files can be flagged offline.</summary>
    public List<CompilationErrorDto> ErrorLocations { get; set; } = new();
    public int ErrorLocationsOmitted { get; set; }
}

public class CompilationErrorDto
{
    public string? File { get; set; }
    public int Line { get; set; }
    public string? Id { get; set; }
}

public class MeasurementSummaryDto
{
    public int MethodEntities { get; set; }
    public int ClassEntities { get; set; }
    public int Values { get; set; }
    public int NotApplicable { get; set; }
    public int Failed { get; set; }
}

public class EntityMetricsDto
{
    /// <summary>Roslyn documentation-comment id; unique within the project. Combine with the project name for a global key.</summary>
    public required string Id { get; set; }

    public string? Kind { get; set; }
    public string? Level { get; set; }
    public string? Name { get; set; }
    public string? ContainingType { get; set; }

    // Revision-specific location (not an identity).
    public string? File { get; set; }
    public int StartLine { get; set; }
    public int EndLine { get; set; }

    /// <summary>metric key -> measurement</summary>
    public SortedDictionary<string, MetricValueDto> Metrics { get; set; } = new();
}

public class MetricValueDto
{
    /// <summary>value | not_applicable | failed</summary>
    public required string Status { get; set; }

    /// <summary>Present only when status is "value". Zero is a valid value.</summary>
    public double? Value { get; set; }

    public string? Reason { get; set; }
    public SortedDictionary<string, double>? Attributes { get; set; }
}
