using System.Collections.Generic;
using System.Collections.Immutable;
using System.Linq;
using CodeMetricsAnalyzer.Analyzers.BaseAnalyzers;
using CodeMetricsAnalyzer.Analyzers.Configurations;
using CodeMetricsAnalyzer.Analyzers.Measurements;
using CodeMetricsAnalyzer.Analyzers.Diagnostics;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using Microsoft.CodeAnalysis.Diagnostics;

namespace CodeMetricsAnalyzer.Analyzers
{
    [DiagnosticAnalyzer(LanguageNames.CSharp)]
    public class LCOM5Analyzer : ClassAnalyzer
    {
        public LCOM5Analyzer(AnalyzerConfiguration config, IMetricsSink sink = null) : base(config, sink)
        {
        }

        public override ImmutableArray<DiagnosticDescriptor> SupportedDiagnostics
            => ImmutableArray.Create(DiagnosticDescriptors.LCOM5Rule);

        protected override string MetricName => MetricNames.Lcom5;
        protected override string MetricDiagnosticId => DiagnosticIdentifiers.LCOM5;

        protected override void AnalyzeClass(ClassAnalysisContext context)
        {
            var typeDeclaration = context.Declaration;
            var typeSymbol = context.TypeSymbol;

            // Only non-static ordinary methods written by the author are meaningful for LCOM
            // (compiler-synthesised record members are excluded).
            var methods = typeSymbol.GetMembers().OfType<IMethodSymbol>()
                .Where(m => m.MethodKind == MethodKind.Ordinary && !m.IsStatic && context.IsAuthored(m))
                .ToList();

            // l = number of tracked instance attributes (non-static explicit fields + properties).
            // Backing fields of auto-properties are excluded to avoid double-counting.
            int l = MetricsHelper.GetTrackedMemberCount(typeSymbol, context.IsAuthored);
            int k = methods.Count;

            // The formula (a - k*l) / (l - k*l) is undefined for k <= 1 or l == 0 (zero denominator): those are
            // "not applicable". Otherwise the value is computed and `eligible` records whether the configured
            // minimum-size policy would report it; diagnostics are only produced for eligible classes.
            bool eligible = k >= _config.LCOM5Analysis.MinimumMethodCount && l >= _config.LCOM5Analysis.MinimumMemberCount;

            if (k <= 1 || l == 0)
            {
                RecordNotApplicable(context.Entity, k == 0 ? "no_instance_methods" : k == 1 ? "single_method" : "no_attributes",
                    Attrs("method_count", k, "member_count", l, "eligible", 0));
                return;
            }

            if (!eligible && !CollectsMeasurements)
                return;

            var methodAccesses = new Dictionary<IMethodSymbol, HashSet<ISymbol>>(SymbolEqualityComparer.Default);

            foreach (var method in methods)
            {
                var accessedMembers = new HashSet<ISymbol>(SymbolEqualityComparer.Default);

                foreach (var syntaxRef in method.DeclaringSyntaxReferences)
                {
                    if (!(syntaxRef.GetSyntax() is MethodDeclarationSyntax syntax))
                        continue;

                    var methodSemanticModel = context.GetSemanticModel(syntax.SyntaxTree);

                    // Use operation-based analysis so that auto-property accesses are counted.
                    Microsoft.CodeAnalysis.IOperation rootOp = null;
                    if (syntax.Body != null)
                        rootOp = methodSemanticModel.GetOperation(syntax.Body);
                    else if (syntax.ExpressionBody?.Expression != null)
                        rootOp = methodSemanticModel.GetOperation(syntax.ExpressionBody.Expression);

                    if (rootOp != null)
                        MetricsHelper.CollectMemberAccesses(rootOp, accessedMembers, typeSymbol, context.IsAuthored);
                }

                methodAccesses[method] = accessedMembers;
            }

            // a = total member-method access pairs (sum of distinct members accessed per method).
            double a = methodAccesses.Values.Sum(members => members.Count);

            // Henderson-Sellers (1996): LCOM5 = (a̅ - k) / (1 - k)
            // where a̅ = a/l (mean number of methods accessing each attribute).
            // Rewritten to avoid a separate division: (a - k*l) / (l - k*l).
            // Denominator is always negative for k > 1, l >= 1, so result is in [0, k/(k-1)].
            double denominator = l - ((double)k * l);
            double lcom5 = (a - ((double)k * l)) / denominator;

            RecordValue(context.Entity, lcom5,
                Attrs("method_count", k, "member_count", l, "access_pairs", a, "eligible", eligible ? 1 : 0));

            if (eligible && lcom5 > _config.LCOM5Analysis.CohesionThreshold)
            {
                ReportDiagnostics(
                    context,
                    DiagnosticDescriptors.LCOM5Rule,
                    typeDeclaration.Identifier.GetLocation(),
                    typeSymbol.Name,
                    lcom5);
            }
        }
    }
}
