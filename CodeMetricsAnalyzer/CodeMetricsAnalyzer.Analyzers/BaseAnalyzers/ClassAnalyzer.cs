using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Linq;
using CodeMetricsAnalyzer.Analyzers.Configurations;
using CodeMetricsAnalyzer.Analyzers.Measurements;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using Microsoft.CodeAnalysis.Diagnostics;

namespace CodeMetricsAnalyzer.Analyzers.BaseAnalyzers
{
    public abstract class ClassAnalyzer : BaseCodeMetricsAnalyzer
    {
        public ClassAnalyzer(AnalyzerConfiguration config, IMetricsSink sink = null) : base(config, sink)
        {
        }

        public override void Initialize(AnalysisContext context)
        {
            context.ConfigureGeneratedCodeAnalysis(GeneratedCodeAnalysisFlags.None);
            context.EnableConcurrentExecution();
            context.RegisterCompilationStartAction(OnCompilationStart);
        }

        private void OnCompilationStart(CompilationStartAnalysisContext start)
        {
            // With GeneratedCodeAnalysisFlags.None the host only delivers declarations that live in
            // hand-written trees. Collect them per type symbol and analyse each type exactly once, at
            // compilation end, using ALL of its hand-written declarations. Choosing the canonical
            // declaration among the delivered ones (instead of among all declarations) means a partial
            // type is never skipped because its lexically-first part happens to be generated, and the
            // diagnostic location does not depend on thread scheduling.
            var collected = new ConcurrentDictionary<INamedTypeSymbol, ConcurrentBag<DeclarationInfo>>(SymbolEqualityComparer.Default);

            start.RegisterSyntaxNodeAction(
                nodeContext =>
                {
                    var declaration = (TypeDeclarationSyntax)nodeContext.Node;
                    var symbol = nodeContext.SemanticModel.GetDeclaredSymbol(declaration, nodeContext.CancellationToken);
                    if (symbol == null)
                        return;

                    collected
                        .GetOrAdd(symbol, _ => new ConcurrentBag<DeclarationInfo>())
                        .Add(new DeclarationInfo(declaration, nodeContext.SemanticModel));
                },
                SyntaxKind.ClassDeclaration,
                SyntaxKind.StructDeclaration,
                SyntaxKind.RecordDeclaration,
                SyntaxKind.RecordStructDeclaration);

            start.RegisterCompilationEndAction(endContext =>
            {
                var types = collected
                    .Select(kv => (Symbol: kv.Key, Parts: Order(kv.Value)))
                    .OrderBy(t => t.Parts[0].Declaration.SyntaxTree.FilePath, StringComparer.Ordinal)
                    .ThenBy(t => t.Parts[0].Declaration.SpanStart);

                foreach (var (symbol, parts) in types)
                {
                    endContext.CancellationToken.ThrowIfCancellationRequested();
                    var models = new Dictionary<SyntaxTree, SemanticModel>();
                    foreach (var part in parts)
                        models[part.Declaration.SyntaxTree] = part.Model;

                    var classContext = new ClassAnalysisContext(
                        symbol,
                        parts.Select(p => p.Declaration).ToList(),
                        models,
                        endContext);

                    if (_sink == null)
                    {
                        AnalyzeClass(classContext);
                        continue;
                    }

                    classContext.Entity = EntityFactory.ForType(symbol, parts[0].Declaration);
                    try
                    {
                        AnalyzeClass(classContext);
                    }
                    catch (Exception ex) when (!(ex is OperationCanceledException))
                    {
                        RecordFailed(classContext.Entity, ex.GetType().Name);
                    }
                }
            });
        }

        private static List<DeclarationInfo> Order(IEnumerable<DeclarationInfo> parts) =>
            parts
                .OrderBy(p => p.Declaration.SyntaxTree.FilePath, StringComparer.Ordinal)
                .ThenBy(p => p.Declaration.SpanStart)
                .ToList();

        protected abstract void AnalyzeClass(ClassAnalysisContext context);

        private readonly struct DeclarationInfo
        {
            public DeclarationInfo(TypeDeclarationSyntax declaration, SemanticModel model)
            {
                Declaration = declaration;
                Model = model;
            }

            public TypeDeclarationSyntax Declaration { get; }
            public SemanticModel Model { get; }
        }
    }
}
