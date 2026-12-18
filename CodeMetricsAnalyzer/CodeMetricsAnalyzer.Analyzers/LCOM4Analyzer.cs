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
    public class LCOM4Analyzer : ClassAnalyzer
    {
        public override ImmutableArray<DiagnosticDescriptor> SupportedDiagnostics
            => ImmutableArray.Create(DiagnosticDescriptors.LCOM4Rule);

        public LCOM4Analyzer(AnalyzerConfiguration config, IMetricsSink sink = null) : base(config, sink)
        {
        }

        protected override string MetricName => MetricNames.Lcom4;
        protected override string MetricDiagnosticId => DiagnosticIdentifiers.LCOM4;

        protected override void AnalyzeClass(ClassAnalysisContext context)
        {
            var typeDecl = context.Declaration;
            var typeSymbol = context.TypeSymbol;

            // Only non-static ordinary methods written by the author are meaningful for LCOM.
            // Compiler-synthesised and generated-part methods (record ToString/Equals/GetHashCode/PrintMembers/Clone/
            // Deconstruct, ...) are not part of the class design and would otherwise appear as
            // isolated graph nodes.
            var methods = typeSymbol.GetMembers().OfType<IMethodSymbol>()
                .Where(m => m.MethodKind == MethodKind.Ordinary && !m.IsStatic && context.IsAuthored(m))
                .ToList();

            int memberCount = MetricsHelper.GetTrackedMemberCount(typeSymbol, context.IsAuthored);

            // Policy: the value is computed whenever it is mathematically defined (at least one instance method);
            // `eligible` records whether the configured minimum-size policy would report it, so the policy can be
            // changed offline. Diagnostics are still only produced for eligible classes.
            bool eligible = methods.Count >= _config.LCOM4Analysis.MinimumMethodCount &&
                            memberCount >= _config.LCOM4Analysis.MinimumMemberCount;

            if (methods.Count == 0)
            {
                RecordNotApplicable(context.Entity, "no_instance_methods",
                    Attrs("method_count", 0, "member_count", memberCount, "eligible", 0));
                return;
            }

            if (!eligible && !CollectsMeasurements)
                return;

            // O(1) membership test for called-method detection (fixes O(n) per invocation).
            var methodSet = new HashSet<IMethodSymbol>(methods, SymbolEqualityComparer.Default);

            var methodGraph = new Dictionary<IMethodSymbol, HashSet<IMethodSymbol>>(SymbolEqualityComparer.Default);
            foreach (var method in methods)
                methodGraph[method] = new HashSet<IMethodSymbol>(SymbolEqualityComparer.Default);
            var memberAccessMap = new Dictionary<IMethodSymbol, HashSet<ISymbol>>(SymbolEqualityComparer.Default);

            foreach (var method in methods)
            {
                var accessedMembers = new HashSet<ISymbol>(SymbolEqualityComparer.Default);

                foreach (var syntaxRef in method.DeclaringSyntaxReferences)
                {
                    if (!(syntaxRef.GetSyntax() is MethodDeclarationSyntax methodNode))
                        continue;

                    // Use the tree-specific semantic model so cross-file partial classes work.
                    var methodSemanticModel = context.GetSemanticModel(methodNode.SyntaxTree);

                    // Collect field + property accesses via operation analysis so that
                    // auto-property access (this.Prop = x) is counted, not just raw field writes.
                    Microsoft.CodeAnalysis.IOperation rootOp = null;
                    if (methodNode.Body != null)
                        rootOp = methodSemanticModel.GetOperation(methodNode.Body);
                    else if (methodNode.ExpressionBody?.Expression != null)
                        rootOp = methodSemanticModel.GetOperation(methodNode.ExpressionBody.Expression);

                    if (rootOp != null)
                        MetricsHelper.CollectMemberAccesses(rootOp, accessedMembers, typeSymbol, context.IsAuthored);

                    // Connect methods that call each other directly. LCOM4 is defined on the UNDIRECTED
                    // method graph, so the edge is added in both directions; a one-way edge would make
                    // the component count depend on the order in which methods are declared.
                    foreach (var invocation in methodNode.DescendantNodes().OfType<InvocationExpressionSyntax>())
                    {
                        var called = methodSemanticModel.GetSymbolInfo(invocation).Symbol as IMethodSymbol;
                        if (called != null &&
                            methodSet.Contains(called) &&
                            !SymbolEqualityComparer.Default.Equals(called, method))
                        {
                            methodGraph[method].Add(called);
                            methodGraph[called].Add(method);
                        }
                    }
                }

                memberAccessMap[method] = accessedMembers;
            }

            // Connect methods that share at least one accessed member.
            for (int i = 0; i < methods.Count; i++)
            {
                for (int j = i + 1; j < methods.Count; j++)
                {
                    if (memberAccessMap[methods[i]].Overlaps(memberAccessMap[methods[j]]))
                    {
                        methodGraph[methods[i]].Add(methods[j]);
                        methodGraph[methods[j]].Add(methods[i]);
                    }
                }
            }

            // Count connected components via DFS.
            var visited = new HashSet<IMethodSymbol>(SymbolEqualityComparer.Default);
            int components = 0;

            foreach (var method in methods)
            {
                if (visited.Contains(method))
                    continue;

                components++;
                var stack = new Stack<IMethodSymbol>();
                stack.Push(method);

                while (stack.Count > 0)
                {
                    var node = stack.Pop();
                    if (!visited.Add(node))
                        continue;

                    foreach (var neighbor in methodGraph[node])
                        stack.Push(neighbor);
                }
            }

            RecordValue(context.Entity, components,
                Attrs("method_count", methods.Count, "member_count", memberCount, "eligible", eligible ? 1 : 0));

            if (eligible && components > _config.LCOM4Analysis.CohesionThreshold)
            {
                ReportDiagnostics(
                    context,
                    DiagnosticDescriptors.LCOM4Rule,
                    typeDecl.Identifier.GetLocation(),
                    typeSymbol.Name,
                    components);
            }
        }
    }
}
