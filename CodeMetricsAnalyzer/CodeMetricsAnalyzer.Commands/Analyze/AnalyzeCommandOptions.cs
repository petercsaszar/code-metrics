using CodeMetricsAnalyzer.Analyzers.Configurations;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Threading.Tasks;

namespace CodeMetricsAnalyzer.Commands.Analyze
{
    public class AnalyzeCommandOptions
    {
        public FileInfo Source { get; set; } = null!;
        public string? Output { get; set; }
        public string? ReportOutput { get; set; }
        public string? HistoryDirectory { get; set; }
        public string? MSBuildPath { get; set; }

        /// <summary>Path of the structured, threshold-independent metrics export (JSON). Null = not requested.</summary>
        public string? MetricsOutput { get; set; }

        /// <summary>Where the effective configuration was loaded from (informational; recorded in the export).</summary>
        public string? ConfigurationSource { get; set; }
        public required AnalyzerConfiguration AnalyzerConfiguration { get; set; }
    }
}
