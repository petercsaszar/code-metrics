using System.Collections.Generic;
using System.Threading;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using Microsoft.CodeAnalysis.Diagnostics;

namespace CodeMetricsAnalyzer.Analyzers.BaseAnalyzers
{
    /// <summary>
    /// Everything a class-level metric needs to analyse ONE type, however many declarations it has.
    /// <see cref="Declarations"/> lists the hand-written (non-generated) declarations that the analyzer host
    /// delivered for the type, in deterministic order (ordinal file path, then position); the first one is the
    /// canonical declaration at which the diagnostic is reported.
    /// </summary>
    public sealed class ClassAnalysisContext
    {
        private readonly IReadOnlyDictionary<SyntaxTree, SemanticModel> _models;
        private readonly CompilationAnalysisContext _compilationContext;

        internal ClassAnalysisContext(
            INamedTypeSymbol typeSymbol,
            IReadOnlyList<TypeDeclarationSyntax> declarations,
            IReadOnlyDictionary<SyntaxTree, SemanticModel> models,
            CompilationAnalysisContext compilationContext)
        {
            TypeSymbol = typeSymbol;
            Declarations = declarations;
            _models = models;
            _compilationContext = compilationContext;
        }

        public INamedTypeSymbol TypeSymbol { get; }

        /// <summary>Hand-written declarations of the type; element 0 is the canonical one.</summary>
        public IReadOnlyList<TypeDeclarationSyntax> Declarations { get; }

        public TypeDeclarationSyntax Declaration => Declarations[0];

        public CancellationToken CancellationToken => _compilationContext.CancellationToken;

        public Compilation Compilation => _compilationContext.Compilation;

        /// <summary>Semantic model for any tree of the compilation (members may live in generated parts).</summary>
        public SemanticModel GetSemanticModel(SyntaxTree tree)
        {
            if (_models.TryGetValue(tree, out var model))
                return model;
#pragma warning disable RS1030 // trees of generated partial parts are not delivered by the host
            return _compilationContext.Compilation.GetSemanticModel(tree);
#pragma warning restore RS1030
        }

        public void ReportDiagnostic(Diagnostic diagnostic) => _compilationContext.ReportDiagnostic(diagnostic);
    }
}
