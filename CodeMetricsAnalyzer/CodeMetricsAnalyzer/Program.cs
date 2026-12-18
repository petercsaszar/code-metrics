using System.Collections.Immutable;
using CodeMetricsAnalyzer.Analyzers;
using System.CommandLine;
using System.CommandLine.Invocation;
using System.Reflection;
using System.Text;
using System.Text.Json;
using System.Globalization;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.Diagnostics;
using System.Runtime.InteropServices;
using CodeMetricsAnalyzer.Commands.Analyze;
using CodeMetricsAnalyzer.Analyzers.Configurations;

namespace CodeMetricsAnalyzer;

public class Program
{
    public static async Task<int> Main(string[] args)
    {
        CultureInfo.DefaultThreadCurrentCulture = new CultureInfo("en-US");
        CultureInfo.DefaultThreadCurrentUICulture = new CultureInfo("en-US");
        
        var rootCommand = new RootCommand
        {
            CreateAnalyzeCommand()
        };

        // The exit code MUST reach the process: 0 = finished (see the metrics export "status" for completeness),
        // 1 = workspace could not be opened, 2 = unexpected error, 3 = no project could be analyzed.
        // (Before 1.2.0 the return value of InvokeAsync was discarded and the process always exited with 0.)
        return await rootCommand.InvokeAsync(args);
    }

    private static Command CreateAnalyzeCommand()
    {
        var sourceArgument = new Argument<FileInfo>(
            name: "source",
            description: "Project or solution to analyze."
        );
        sourceArgument.AddValidator(result =>
        {
            var source = result.GetValueForArgument(sourceArgument);
            if (source == null || !source.Exists)
            {
                result.ErrorMessage = "The provided source path is invalid.";
                return;
            }

            if (source.Extension != ".sln" && source.Extension != ".slnx" && source.Extension != ".csproj")
            {
                result.ErrorMessage = "The provided source file is not a project or solution.";
            }
        });

        var outputOption = new Option<string?>(
            name: "--output",
            description: "Output file path."
        );

        var reportOutputOption = new Option<string?>(
            name: "--report-output",
            description: "Report output folder path."
        );

        var historyDirectoryOption = new Option<string?>(
            name: "--history-dir",
            description: "Directory path for storing historical metrics. Defaults to '<report-output>/history' if report output is specified."
        );

        var metricsOutputOption = new Option<string?>(
            name: "--metrics-output",
            description: "Write a structured JSON export of EVERY metric value of every entity (independent of thresholds), " +
                         "with per-metric status (value / not_applicable / failed), entity ids, compilation health and the effective configuration. " +
                         "With this option a failing project is recorded instead of aborting the run."
        );

        var configOption = new Option<string?>(
            name: "--config",
            description: "Path of the analyzer configuration JSON (same schema as appsettings.json). " +
                         "Default: appsettings.json next to the executable. The effective configuration is recorded in every export."
        );
        configOption.AddValidator(result =>
        {
            var path = result.GetValueForOption(configOption);
            if (path is not null && !System.IO.File.Exists(path))
            {
                result.ErrorMessage = $"The provided configuration file does not exist: {path}";
            }
        });

        var msbuildOption = new Option<string?>(
            name: "--msbuild-path",
            description: "Path to MSBuild installation to use."
        );
        msbuildOption.AddValidator(result =>
        {
            var location = result.GetValueForOption(msbuildOption);
            if (location == null || !System.IO.Directory.Exists(location))
            {
                result.ErrorMessage = "The provided MSBuild location is invalid.";
                return;
            }
        });

        var command = new Command("analyze", "Performs code metrics analysis on the provided project or solution.")
        {
            sourceArgument,
            outputOption,
            reportOutputOption,
            historyDirectoryOption,
            metricsOutputOption,
            configOption,
            msbuildOption
        };

        command.SetHandler(async (InvocationContext context) =>
        {
            var cancellationToken = context.GetCancellationToken();

            var source = context.ParseResult.GetValueForArgument(sourceArgument);
            var output = context.ParseResult.GetValueForOption(outputOption);
            var reportOutput = context.ParseResult.GetValueForOption(reportOutputOption);
            var historyDirectory = context.ParseResult.GetValueForOption(historyDirectoryOption);
            var msbuildPath = context.ParseResult.GetValueForOption(msbuildOption);
            var metricsOutput = context.ParseResult.GetValueForOption(metricsOutputOption);
            var configPath = context.ParseResult.GetValueForOption(configOption);
            var analyzerConfiguration = await LoadAppSettingsAsync(configPath, cancellationToken);

            var options = new AnalyzeCommandOptions
            {
                Source = source,
                Output = output,
                ReportOutput = reportOutput,
                HistoryDirectory = historyDirectory,
                MSBuildPath = msbuildPath,
                MetricsOutput = metricsOutput,
                ConfigurationSource = configPath is null ? "appsettings.json (next to executable)" : System.IO.Path.GetFileName(configPath),
                AnalyzerConfiguration = analyzerConfiguration
            };

            using var analyzeCommand = new AnalyzeCommand(options);
            context.ExitCode = await analyzeCommand.RunAnalysisAsync(cancellationToken);
        });

        return command;
    }

    private static async Task<AnalyzerConfiguration> LoadAppSettingsAsync(string? configPath, CancellationToken cancellationToken = default)
    {
        if (configPath is not null)
        {
            var custom = JsonSerializer.Deserialize<AnalyzerConfiguration>(await File.ReadAllTextAsync(configPath, cancellationToken));
            return custom ?? throw new Exception($"Error loading configuration file {configPath}.");
        }

        var directory = new FileInfo(Assembly.GetExecutingAssembly().Location).Directory?.FullName;
        if (directory is null)
        {
            throw new Exception("Error determining executing assembly directory.");
        }

        var path = Path.Combine(directory, "appsettings.json");
        var json = await File.ReadAllTextAsync(path, cancellationToken);
        var appSettings = JsonSerializer.Deserialize<AnalyzerConfiguration>(json);
        if (appSettings is null)
        {
            throw new Exception("Error loading appsettings.json file.");
        }

        return appSettings;
    }
}
