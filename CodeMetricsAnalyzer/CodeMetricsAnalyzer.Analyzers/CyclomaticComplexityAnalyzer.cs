using System.Collections.Immutable;
using CodeMetricsAnalyzer.Analyzers.BaseAnalyzers;
using CodeMetricsAnalyzer.Analyzers.Configurations;
using CodeMetricsAnalyzer.Analyzers.Measurements;
using CodeMetricsAnalyzer.Analyzers.Diagnostics;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.Diagnostics;

namespace CodeMetricsAnalyzer.Analyzers
{
    [DiagnosticAnalyzer(LanguageNames.CSharp)]
    public class CyclomaticComplexityAnalyzer : MethodAnalyzer
    {
        public CyclomaticComplexityAnalyzer(AnalyzerConfiguration config, IMetricsSink sink = null) : base(config, sink)
        {
        }

        public override ImmutableArray<DiagnosticDescriptor> SupportedDiagnostics
            => ImmutableArray.Create(DiagnosticDescriptors.CyclomaticComplexityRule);

        protected override string MetricName => MetricNames.CyclomaticComplexity;
        protected override string MetricDiagnosticId => DiagnosticIdentifiers.CyclomaticComplexity;

        protected override void AnalyzeMethod(SyntaxNodeAnalysisContext context)
        {
            var entity = Entity(context);

            if (!TryGetMemberComponents(context.Node,
                    out var identifier, out _, out _, out _))
            {
                RecordNoBody(context, entity);
                return;
            }

            var rootOp = GetMemberOperation(context.SemanticModel, context.Node, context.CancellationToken);
            if (rootOp == null)
            {
                RecordNoBody(context, entity);
                return;
            }

            int complexity = MetricsHelper.CalculateCyclomaticComplexity(rootOp);
            RecordValue(entity, complexity);

            if (complexity > _config.CyclomaticComplexityAnalysis.MaximumComplexity)
            {
                ReportDiagnostics(
                    context,
                    DiagnosticDescriptors.CyclomaticComplexityRule,
                    identifier.GetLocation(),
                    identifier.Text,
                    complexity);
            }
        }
    }
}
