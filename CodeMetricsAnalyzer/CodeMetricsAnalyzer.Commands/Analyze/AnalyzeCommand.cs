using CodeMetricsAnalyzer.Analyzers;
using CodeMetricsAnalyzer.Analyzers.Measurements;
using CodeMetricsAnalyzer.ResultExporter;
using CodeMetricsAnalyzer.ResultExporter.DTOs;
using Microsoft.Build.Locator;
using Microsoft.Build.Tasks;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.Diagnostics;
using Microsoft.CodeAnalysis.MSBuild;
using System;
using System.Collections.Generic;
using System.Collections.Immutable;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Xml.Linq;

namespace CodeMetricsAnalyzer.Commands.Analyze
{
    public class AnalyzeCommand : IDisposable
    {
        private readonly AnalyzeCommandOptions _options;
        private readonly IResultExporter _resultExporter = new XmlResultExporter();
        private readonly HtmlReportGenerator _htmlReportGenerator = new HtmlReportGenerator();
        private MSBuildWorkspace? _workspace;
        private readonly List<ProjectMetricsDto> _metricsProjects = new();
        private DateTime _startedUtc;

        public AnalyzeCommand(AnalyzeCommandOptions options)
        {
            _options = options;
        }

        public async Task<int> RunAnalysisAsync(CancellationToken cancellationToken = default)
        {
            _startedUtc = DateTime.UtcNow;
            try
            {
                return await AnalyzeAsync(cancellationToken);
            }
            catch (WorkspaceDiagnosticsException)
            {
                WriteWorkspaceDiagnostics();
                await TryWriteFailedMetricsExportAsync("workspace could not be opened (workspace failure diagnostics)", cancellationToken);
                return 1;
            }
            catch (Exception e)
            {
                // TODO better error handling/logging
                ConsoleWriteLineWithColor(ConsoleColor.Red, e.Message);
                Console.WriteLine("Try defining the MSBuild path using the --msbuild-path option.");
                await TryWriteFailedMetricsExportAsync(Describe(e), cancellationToken);
                return 2;
            }
        }

        /// <returns>0 = finished (inspect the metrics export "status" for completeness); 3 = no project could be analyzed.</returns>
        private async Task<int> AnalyzeAsync(CancellationToken cancellationToken = default)
        {
            CreateWorkspace();

            var analyzers = AnalyzerFactory.CreateAnalyzers(_options.AnalyzerConfiguration);

            var results = (await AnalyzeAsync(analyzers, cancellationToken)).ToList();

            WriteAnalysisResults(results);

            int exitCode = 0;
            if (_options.MetricsOutput is not null)
            {
                var export = BuildMetricsExport(failure: null);
                await MetricsJsonExporter.ExportAsync(_options.MetricsOutput, export, cancellationToken);
                ConsoleWriteLineWithColor(
                    export.Status == "complete" ? ConsoleColor.Green : ConsoleColor.Yellow,
                    $"Metrics export ({export.Status}): {_options.MetricsOutput}");
                if (export.Status == "failed")
                    exitCode = 3;
            }

            if (_options.Output is not null)
            {
                await _resultExporter.ExportResultsAsync(_options.Output, new ResultExporterArguments
                {
                    ProjectDiagnostics = results,
                    SolutionDirectory = Path.GetDirectoryName(_options.Source.FullName),
                    AnalyzerVersion = ConfigurationSnapshot.GetAnalyzerVersion(),
                    Configuration = ConfigurationSnapshot.Create(_options.AnalyzerConfiguration)
                }, cancellationToken);
            }

            if (_options.ReportOutput is not null)
            {
                ConsoleWriteLineWithColor(ConsoleColor.Cyan, $"Generating HTML report at: {_options.ReportOutput}");

                // Default history directory to reports/history if not specified
                var historyDir = _options.HistoryDirectory ?? Path.Combine(_options.ReportOutput, "history");

                await _htmlReportGenerator.GenerateReportAsync(
                    _options.ReportOutput, 
                    new ResultExporterArguments
                    {
                        ProjectDiagnostics = results,
                        SolutionDirectory = Path.GetDirectoryName(_options.Source.FullName)
                    }, 
                    historyDir,
                    cancellationToken);
                ConsoleWriteLineWithColor(ConsoleColor.Green, "HTML report generated successfully!");
            }

            return exitCode;
        }

        private async Task<IEnumerable<ProjectDiagnosticsDto>> AnalyzeAsync(ImmutableArray<DiagnosticAnalyzer> analyzers, CancellationToken cancellationToken = default)
        {
            if (_options.Source.Extension == ".slnx")
            {
                // Handle .slnx files by parsing projects manually
                return await AnalyzeSlnxFileAsync(analyzers, cancellationToken);
            }

            var isSolution = _options.Source.Extension == ".sln";
            if (isSolution)
            {
                var solution = await _workspace!.OpenSolutionAsync(_options.Source.FullName, null, cancellationToken);
                CheckForWorkspaceDiagnostics();
                return await AnalyzeSolutionAsync(solution, analyzers, cancellationToken);
            }
            else
            {
                var project = await _workspace!.OpenProjectAsync(_options.Source.FullName, null, cancellationToken);
                CheckForWorkspaceDiagnostics();
                var result = await AnalyzeProjectAsync(project, analyzers, cancellationToken);
                return result is null ? [] : [result];
            }
        }

        private async Task<IEnumerable<ProjectDiagnosticsDto>> AnalyzeSlnxFileAsync(ImmutableArray<DiagnosticAnalyzer> analyzers, CancellationToken cancellationToken)
        {
            ConsoleWriteLineWithColor(ConsoleColor.Cyan, "Parsing .slnx file...");

            var projectPaths = ParseSlnxFile(_options.Source.FullName);
            var solutionDir = Path.GetDirectoryName(_options.Source.FullName) ?? throw new Exception("Unable to determine solution directory.");

            ConsoleWriteLineWithColor(ConsoleColor.Cyan, $"Found {projectPaths.Count} project(s) in solution.");

            var results = new List<ProjectDiagnosticsDto>();

            foreach (var projectPath in projectPaths)
            {
                cancellationToken.ThrowIfCancellationRequested();

                var fullProjectPath = Path.IsPathRooted(projectPath) 
                    ? projectPath 
                    : Path.GetFullPath(Path.Combine(solutionDir, projectPath));

                if (!File.Exists(fullProjectPath))
                {
                    ConsoleWriteLineWithColor(ConsoleColor.Yellow, $"Warning: Project file not found: {fullProjectPath}");
                    continue;
                }

                try
                {
                    var project = await _workspace!.OpenProjectAsync(fullProjectPath, null, cancellationToken);
                    CheckForWorkspaceDiagnostics();

                    if (project.Language != LanguageNames.CSharp)
                    {
                        ConsoleWriteLineWithColor(ConsoleColor.Yellow, $"Skipping non-C# project: {project.Name}");
                        continue;
                    }

                    var result = await AnalyzeProjectAsync(project, analyzers, cancellationToken);
                    if (result is not null)
                    {
                        results.Add(result);
                        ConsoleWriteLineWithColor(ConsoleColor.Green, $"Analyzed: {project.Name}");
                    }
                }
                catch (Exception ex)
                {
                    ConsoleWriteLineWithColor(ConsoleColor.Yellow, $"Warning: Failed to analyze project {fullProjectPath}: {ex.Message}");
                }
            }

            return results;
        }

        private static List<string> ParseSlnxFile(string slnxPath)
        {
            var projectPaths = new List<string>();

            try
            {
                var xml = System.Xml.Linq.XDocument.Load(slnxPath);
                var ns = xml.Root?.Name.Namespace ?? System.Xml.Linq.XNamespace.None;

                // Look for Project elements with Path attribute
                var projects = xml.Descendants(ns + "Project")
                    .Select(p => p.Attribute("Path")?.Value)
                    .Where(path => !string.IsNullOrWhiteSpace(path) && 
                                   (path!.EndsWith(".csproj", StringComparison.OrdinalIgnoreCase) ||
                                    path.EndsWith(".vbproj", StringComparison.OrdinalIgnoreCase) ||
                                    path.EndsWith(".fsproj", StringComparison.OrdinalIgnoreCase)))
                    .Select(path => path!);

                projectPaths.AddRange(projects);
            }
            catch (Exception ex)
            {
                throw new Exception($"Failed to parse .slnx file: {ex.Message}", ex);
            }

            return projectPaths;
        }

        private void CreateWorkspace()
        {
            // TODO export to config
            var properties = new Dictionary<string, string>
            {
                // ["DesignTimeBuild"] = "true",
                ["BuildingInsideVisualStudio"] = "false",
                ["RunAnalyzers"] = "false",
                ["SkipUnsupportedTargetFrameworks"] = "true",

                ["SuppressTfmSupportBuildWarnings"] = "true",
                ["TreatWarningsAsErrors"] = "false",
                ["CheckEolTargetFramework"] = "false",

                ["RunAnalyzers"] = "false",
                ["NuGetAudit"] = "false",
                ["WarningsAsErrors"] = "",
                ["WarningsNotAsErrors"] = "NU1902;NU1903",
                ["NoWarn"] = "NU1902;NU1903",

                // Allow MSBuildWorkspace to open net*-windows TFM projects on Linux
                ["EnableWindowsTargeting"] = "true",
            };

            Environment.SetEnvironmentVariable("DOTNET_ROLL_FORWARD", "latestMajor");

            
            if (!MSBuildLocator.IsRegistered)
            {
                if (_options.MSBuildPath is not null)
                {
                    MSBuildLocator.RegisterMSBuildPath(_options.MSBuildPath);
                }
                else
                {
                    MSBuildLocator.RegisterDefaults();
                }
            }
            _workspace = MSBuildWorkspace.Create(properties);
        }

        private void CheckForWorkspaceDiagnostics()
        {
            foreach (var diagnostic in _workspace!.Diagnostics)
            {
                if (diagnostic.Message.Contains("is not associated with a language",
                                                StringComparison.OrdinalIgnoreCase) || 
                                               (diagnostic.Message.Contains("has a known", StringComparison.OrdinalIgnoreCase) &&
                                                diagnostic.Message.Contains("vulnerability", StringComparison.OrdinalIgnoreCase)))
                {
                    ConsoleWriteLineWithColor(ConsoleColor.Yellow, $"Warning: {diagnostic.Message}");
                    continue;
                }

               
                if (diagnostic.Kind == WorkspaceDiagnosticKind.Failure)
                {
                    throw new WorkspaceDiagnosticsException();
                }
            }
        }

        private void WriteWorkspaceDiagnostics()
        {
            if (_workspace!.Diagnostics.Count > 0)
            {
                ConsoleWriteLineWithColor(ConsoleColor.Red, "Error opening solution/project.");
                Console.WriteLine("Workspace diagnostics:");
                foreach (var diagnostic in _workspace.Diagnostics)
                {
                    Console.WriteLine($"\t- {diagnostic.Kind}: {diagnostic.Message}");
                }
            }
        }

        private async Task<IEnumerable<ProjectDiagnosticsDto>> AnalyzeSolutionAsync(Solution solution, ImmutableArray<DiagnosticAnalyzer> analyzers, CancellationToken cancellationToken = default)
        {
            var projectIds = solution
                .GetProjectDependencyGraph()
                .GetTopologicallySortedProjects(cancellationToken)
                .ToImmutableArray();

            var results = new List<ProjectDiagnosticsDto>();

            foreach (var projectId in projectIds)
            {
                cancellationToken.ThrowIfCancellationRequested();

                var project = solution.GetProject(projectId);
                if (project == null)
                {
                    throw new InvalidOperationException($"Project with id '{projectId}' was not found in the solution.");
                }

                if (project.Language != LanguageNames.CSharp)
                    continue;

                var result = await AnalyzeProjectAsync(project, analyzers, cancellationToken);

                if (result is not null)
                    results.Add(result);
            }

            return results;
        }

        /// <summary>
        /// Analyzes one project. Without --metrics-output a failure aborts the run (historic behaviour). With it, a
        /// failing project is recorded as "failed" in the metrics export and the run continues with the others, so a
        /// single broken project can neither abort a batch nor be silently mistaken for a project without findings.
        /// </summary>
        private async Task<ProjectDiagnosticsDto?> AnalyzeProjectAsync(Project project, ImmutableArray<DiagnosticAnalyzer> analyzers, CancellationToken cancellationToken = default)
        {
            if (_options.MetricsOutput is null)
                return await AnalyzeProjectCoreAsync(project, analyzers, null, cancellationToken);

            var collector = new MetricsCollector();
            var projectAnalyzers = AnalyzerFactory.CreateAnalyzers(_options.AnalyzerConfiguration, collector);
            try
            {
                return await AnalyzeProjectCoreAsync(project, projectAnalyzers, collector, cancellationToken);
            }
            catch (Exception e) when (e is not OperationCanceledException)
            {
                ConsoleWriteLineWithColor(ConsoleColor.Yellow, $"Warning: project {project.Name} failed: {e.GetType().Name}");
                _metricsProjects.Add(new ProjectMetricsDto
                {
                    Name = project.Name,
                    Path = RelativeToSolution(project.FilePath),
                    Status = "failed",
                    Failure = Describe(e)
                });
                return null;
            }
        }

        private async Task<ProjectDiagnosticsDto> AnalyzeProjectCoreAsync(Project project, ImmutableArray<DiagnosticAnalyzer> analyzers, MetricsCollector? collector, CancellationToken cancellationToken)
        {
            var compilation = await project.GetCompilationAsync(cancellationToken);
            if (compilation == null)
            {
                throw new InvalidOperationException($"Could not obtain compilation for project '{project.Name}'.");
            }

            var compilationWithAnalyzers = new CompilationWithAnalyzers(compilation, analyzers, null as AnalyzerOptions);

            var diagnostics = await compilationWithAnalyzers.GetAnalyzerDiagnosticsAsync(analyzers, cancellationToken);

            if (collector is not null)
                _metricsProjects.Add(BuildProjectMetrics(project, compilation, collector, cancellationToken));

            return new ProjectDiagnosticsDto
            {
                Name = project.Name,
                FilePath = project.FilePath ?? throw new Exception("Project's FilePath property is null."),
                Diagnostics = diagnostics.Select(diagnostic => new DiagnosticDto
                {
                    Id = diagnostic.Id,
                    Severity = diagnostic.Severity.ToString(),
                    Title = diagnostic.Descriptor.Title.ToString(),
                    Description = diagnostic.Descriptor.Description.ToString(),
                    Message = diagnostic.GetMessage(),
                    FilePath = diagnostic.Location.SourceTree?.FilePath ?? string.Empty,
                    Location = new LocationDto
                    {
                        Line = diagnostic.Location.GetMappedLineSpan().StartLinePosition.Line + 1,
                        Character = diagnostic.Location.GetMappedLineSpan().StartLinePosition.Character + 1
                    }
                }).ToList()
            };
        }

        private static void WriteAnalysisResults(IEnumerable<ProjectDiagnosticsDto> results)
        {
            ConsoleWriteLineWithColor(ConsoleColor.Cyan, "Analysis results:");

            var diagnostics = results
                .SelectMany(projectDiagnostic => projectDiagnostic.Diagnostics)
                .GroupBy(diagnostic => diagnostic.Id, diagnostic => diagnostic)
                .ToDictionary(group => group.Key, group => group.ToList());

            int diagnosticCount = diagnostics.Sum(kvp => kvp.Value.Count);
            if (diagnosticCount > 0)
            {
                int maxCountLength = Math.Max(diagnosticCount.ToString().Length, diagnostics.Max(kvp => kvp.Value.Count.ToString().Length));
                int maxIdLength = diagnostics.Max(kvp => kvp.Key.Length);

                foreach (var kvp in diagnostics.OrderBy(kvp => kvp.Key))
                {
                    Console.WriteLine($"{kvp.Value.Count.ToString().PadLeft(maxCountLength)} {kvp.Value[0].Id.PadRight(maxIdLength)} {kvp.Value[0].Title}");
                }
            }

            Console.WriteLine();

            ConsoleWriteLineWithColor(ConsoleColor.Green, $"{diagnosticCount} {((diagnosticCount == 1) ? "diagnostic" : "diagnostics")} found");
        }

        // ----- structured metrics export -----

        private string? RelativeToSolution(string? path)
        {
            if (string.IsNullOrEmpty(path))
                return path;
            var baseDirectory = Path.GetDirectoryName(_options.Source.FullName);
            if (baseDirectory is null)
                return path;
            var relative = Path.GetRelativePath(baseDirectory, path);
            return relative.StartsWith("..", StringComparison.Ordinal) ? path : relative.Replace('\\', '/');
        }

        private static string Describe(Exception e)
        {
            var message = e.Message.Replace('\r', ' ').Replace('\n', ' ');
            return $"{e.GetType().Name}: {(message.Length > 300 ? message[..300] : message)}";
        }

        private ProjectMetricsDto BuildProjectMetrics(Project project, Compilation compilation, MetricsCollector collector, CancellationToken cancellationToken)
        {
            const int maxErrorLocations = 200;

            var health = new CompilationHealthDto { SourceFiles = compilation.SyntaxTrees.Count() };
            foreach (var diagnostic in compilation.GetDiagnostics(cancellationToken))
            {
                if (diagnostic.Severity == DiagnosticSeverity.Warning)
                {
                    health.Warnings++;
                }
                else if (diagnostic.Severity == DiagnosticSeverity.Error)
                {
                    health.Errors++;
                    health.ErrorIds[diagnostic.Id] = health.ErrorIds.GetValueOrDefault(diagnostic.Id) + 1;
                    if (health.ErrorLocations.Count < maxErrorLocations)
                    {
                        var span = diagnostic.Location.GetLineSpan();
                        health.ErrorLocations.Add(new CompilationErrorDto
                        {
                            File = RelativeToSolution(span.Path),
                            Line = span.StartLinePosition.Line + 1,
                            Id = diagnostic.Id
                        });
                    }
                    else
                    {
                        health.ErrorLocationsOmitted++;
                    }
                }
            }

            var entities = new Dictionary<string, EntityMetricsDto>(StringComparer.Ordinal);
            var summary = new MeasurementSummaryDto();
            foreach (var m in collector.Snapshot())
            {
                if (!entities.TryGetValue(m.Entity.Id, out var entity))
                {
                    entity = new EntityMetricsDto
                    {
                        Id = m.Entity.Id,
                        Kind = m.Entity.Kind,
                        Level = m.Entity.Level,
                        Name = m.Entity.Name,
                        ContainingType = m.Entity.ContainingType,
                        File = RelativeToSolution(m.Entity.FilePath),
                        StartLine = m.Entity.StartLine,
                        EndLine = m.Entity.EndLine
                    };
                    entities.Add(entity.Id, entity);
                    if (m.Entity.Level == "class") summary.ClassEntities++; else summary.MethodEntities++;
                }

                var value = new MetricValueDto
                {
                    Status = m.Status switch
                    {
                        MeasurementStatus.Value => "value",
                        MeasurementStatus.Failed => "failed",
                        _ => "not_applicable"
                    },
                    Value = m.Status == MeasurementStatus.Value ? m.Value : null,
                    Reason = m.Reason,
                    Attributes = m.Attributes is null ? null : new SortedDictionary<string, double>(m.Attributes.ToDictionary(kv => kv.Key, kv => kv.Value))
                };
                entity.Metrics[m.Metric] = value;

                switch (m.Status)
                {
                    case MeasurementStatus.Value: summary.Values++; break;
                    case MeasurementStatus.Failed: summary.Failed++; break;
                    default: summary.NotApplicable++; break;
                }
            }

            return new ProjectMetricsDto
            {
                Name = project.Name,
                Path = RelativeToSolution(project.FilePath),
                Status = health.Errors > 0 || summary.Failed > 0 ? "partial" : "complete",
                Compilation = health,
                Summary = summary,
                Entities = entities.Values.OrderBy(e => e.Id, StringComparer.Ordinal).ToList()
            };
        }

        private MetricsExportDto BuildMetricsExport(string? failure)
        {
            var finished = DateTime.UtcNow;
            var configuration = ConfigurationSnapshot.Create(_options.AnalyzerConfiguration);

            var projects = _metricsProjects.OrderBy(p => p.Name, StringComparer.Ordinal).ToList();
            var analyzed = projects.Count(p => p.Status != "failed");
            var status = failure is not null || analyzed == 0 ? "failed"
                : projects.All(p => p.Status == "complete") ? "complete"
                : "partial";

            return new MetricsExportDto
            {
                AnalyzerVersion = ConfigurationSnapshot.GetAnalyzerVersion(),
                Configuration = configuration,
                ConfigurationSha256 = ConfigurationSnapshot.Hash(configuration),
                Source = _options.Source.Name,
                StartedUtc = _startedUtc,
                FinishedUtc = finished,
                DurationSeconds = Math.Round((finished - _startedUtc).TotalSeconds, 3),
                Status = status,
                Failure = failure ?? (analyzed == 0 ? "no project could be analyzed" : null),
                WorkspaceDiagnostics = _workspace?.Diagnostics
                    .Take(50)
                    .Select(d => $"{d.Kind}: {(d.Message.Length > 300 ? d.Message[..300] : d.Message)}".Replace('\r', ' ').Replace('\n', ' '))
                    .ToList() ?? new List<string>(),
                Projects = projects
            };
        }

        private async Task TryWriteFailedMetricsExportAsync(string failure, CancellationToken cancellationToken)
        {
            if (_options.MetricsOutput is null)
                return;
            try
            {
                await MetricsJsonExporter.ExportAsync(_options.MetricsOutput, BuildMetricsExport(failure), cancellationToken);
            }
            catch (Exception e)
            {
                ConsoleWriteLineWithColor(ConsoleColor.Red, $"Could not write the metrics export: {e.Message}");
            }
        }

        public void Dispose()
        {
            _workspace?.Dispose();
        }

        private static void ConsoleWriteLineWithColor(ConsoleColor color, string message)
        {
            var original = Console.ForegroundColor;
            Console.ForegroundColor = color;
            Console.WriteLine(message);
            Console.ForegroundColor = original;
        }
    }
}
