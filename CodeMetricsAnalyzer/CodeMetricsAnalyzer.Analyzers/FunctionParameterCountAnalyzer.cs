using System.Collections.Immutable;
using System.Linq;
using CodeMetricsAnalyzer.Analyzers.BaseAnalyzers;
using CodeMetricsAnalyzer.Analyzers.Configurations;
using CodeMetricsAnalyzer.Analyzers.Measurements;
using CodeMetricsAnalyzer.Analyzers.Diagnostics;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.Diagnostics;

namespace CodeMetricsAnalyzer.Analyzers
{
    [DiagnosticAnalyzer(LanguageNames.CSharp)]
    public class FunctionParameterCountAnalyzer : MethodAnalyzer
    {
        public FunctionParameterCountAnalyzer(AnalyzerConfiguration config, IMetricsSink sink = null) : base(config, sink)
        {
        }

        public override ImmutableArray<DiagnosticDescriptor> SupportedDiagnostics
            => ImmutableArray.Create(DiagnosticDescriptors.FunctionParameterCountRule);

        protected override string MetricName => MetricNames.ParameterCount;
        protected override string MetricDiagnosticId => DiagnosticIdentifiers.FunctionParameterCount;

        protected override void AnalyzeMethod(SyntaxNodeAnalysisContext context)
        {
            var entity = Entity(context);

            if (!TryGetMemberComponents(context.Node,
                    out var identifier, out _, out _, out var parameterList))
            {
                RecordNotApplicable(entity, "out_of_scope");
                return;
            }

            // Scope (author decision 2026-12): methods and constructors only. Accessors, expression-bodied
            // properties and indexers are out of scope (indexer parameters are not counted).
            if (parameterList == null)
            {
                RecordNotApplicable(entity, "out_of_scope");
                return;
            }

            int parameterCount = parameterList.Parameters
                .Count(p => !p.Modifiers.Any(m => m.IsKind(SyntaxKind.ThisKeyword)));

            RecordValue(entity, parameterCount);

            if (parameterCount > _config.FunctionParameterCountAnalysis.ParameterCountThreshold)
            {
                ReportDiagnostics(
                    context,
                    DiagnosticDescriptors.FunctionParameterCountRule,
                    identifier.GetLocation(),
                    identifier.Text,
                    parameterCount,
                    _config.FunctionParameterCountAnalysis.ParameterCountThreshold);
            }
        }
    }
}
