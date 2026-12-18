using System.Xml;
using System.Xml.Linq;

namespace CodeMetricsAnalyzer.ResultExporter;

public class XmlResultExporter : IResultExporter
{
    public async Task ExportResultsAsync(string path, ResultExporterArguments arguments, CancellationToken cancellationToken = default)
    {


        var diagnosticsResults = arguments.ProjectDiagnostics;

        var diagnostics = diagnosticsResults
            .SelectMany(projectDiagnostics => projectDiagnostics.Diagnostics);

        var diagnosticGroups = diagnostics.GroupBy(diagnostic => diagnostic.Id)
            .OrderBy(group => group.Key)
            .Select(group => new XElement(
                "Diagnostic",
                new XAttribute("Id", group.Key),
                new XAttribute("Title", group.First().Title),
                new XAttribute("Count", group.Count()),
                new XElement("Description", group.First().Description)
            ));

        var summaryElement = new XElement(
            "Summary",
            diagnosticGroups
        );

        var projects = diagnosticsResults
            .OrderBy(projectDiagnostics => projectDiagnostics.FilePath)
            .Where(projectDiagnostics => projectDiagnostics.Diagnostics.Count > 0)
            .Select(projectDiagnostics => new XElement(
                "Project",
                new XAttribute("Name", projectDiagnostics.Name),
                new XAttribute("FilePath", projectDiagnostics.FilePath),
                new XElement(
                    "Diagnostics",
                    projectDiagnostics.Diagnostics
                        .OrderBy(diagnostic => diagnostic.FilePath)
                        .ThenBy(diagnostic => diagnostic.Id)
                        .Select(diagnostic => new XElement(
                            "Diagnostic",
                            new XAttribute("Id", diagnostic.Id),
                            new XElement("Severity", diagnostic.Severity),
                            new XElement("Message", diagnostic.Message),
                            new XElement("FilePath", diagnostic.FilePath),
                            new XElement(
                                "Location",
                                new XAttribute("Line", diagnostic.Location.Line),
                                new XAttribute("Character", diagnostic.Location.Character)
                            )
                        ))
                )
            ));

        var projectsElement = new XElement(
            "Projects",
            projects
        );
        
        // Provenance: which analyzer version and which effective configuration produced this file.
        var root = new XElement("CodeMetricsAnalyzer");

        if (arguments.AnalyzerVersion != null)
            root.Add(new XElement("AnalyzerInfo", new XAttribute("Version", arguments.AnalyzerVersion)));

        if (arguments.Configuration != null)
        {
            root.Add(new XElement(
                "Configuration",
                arguments.Configuration.Select(section => new XElement(
                    section.Key,
                    section.Value.Select(setting => new XAttribute(setting.Key, setting.Value))))));
        }

        root.Add(new XElement("CodeAnalysis", summaryElement, projectsElement));

        var document = new XDocument(root);

        using (var fileStream = new FileStream(path, FileMode.Create))
        {
            using (var xmlWriter = XmlWriter.Create(fileStream, new XmlWriterSettings { Async = true, Indent = true }))
            {
                await document.SaveAsync(xmlWriter, cancellationToken);
            }
        }
    }
}
