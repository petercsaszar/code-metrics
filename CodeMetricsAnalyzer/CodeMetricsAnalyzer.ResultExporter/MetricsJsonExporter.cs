using System.Text.Json;
using System.Text.Json.Serialization;
using CodeMetricsAnalyzer.ResultExporter.DTOs;

namespace CodeMetricsAnalyzer.ResultExporter;

public static class MetricsJsonExporter
{
    private static readonly JsonSerializerOptions Options = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
        WriteIndented = false
    };

    public static string Serialize(MetricsExportDto dto) => JsonSerializer.Serialize(dto, Options);

    /// <summary>Writes atomically (temp file + move) so an interrupted run never leaves a truncated export behind.</summary>
    public static async Task ExportAsync(string path, MetricsExportDto dto, CancellationToken cancellationToken = default)
    {
        var directory = Path.GetDirectoryName(Path.GetFullPath(path));
        if (!string.IsNullOrEmpty(directory))
            Directory.CreateDirectory(directory);

        var temp = path + ".tmp";
        await File.WriteAllTextAsync(temp, Serialize(dto), cancellationToken);
        File.Move(temp, path, overwrite: true);
    }
}
