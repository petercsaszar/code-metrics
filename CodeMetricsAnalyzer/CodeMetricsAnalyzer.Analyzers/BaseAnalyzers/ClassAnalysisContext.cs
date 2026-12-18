using System.Collections.Generic;
using System.Linq;
using CodeMetricsAnalyzer.Analyzers.Measurements;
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
        private readonly HashSet<SyntaxTree> _authoredTrees;

        internal ClassAnalysisContext(
            INamedTypeSymbol typeSymbol,
            IReadOnlyList<TypeDeclarationSyntax> declarations,
            IReadOnlyDictionary<SyntaxTree, SemanticModel> models,
            CompilationAnalysisContext compilationContext)
        {
            TypeSymbol = typeSymbol;
            Declarations = declarations;
            _authoredTrees = new HashSet<SyntaxTree>(declarations.Select(d => d.SyntaxTree));
            _models = models;
            _compilationContext = compilationContext;
        }

        public INamedTypeSymbol TypeSymbol { get; }

        /// <summary>Entity identity for the structured export; null when no metrics sink is attached.</summary>
        public EntityInfo Entity { get; internal set; }

        /// <summary>Hand-written declarations of the type; element 0 is the canonical one.</summary>
        public IReadOnlyList<TypeDeclarationSyntax> Declarations { get; }

        public TypeDeclarationSyntax Declaration => Declarations[0];

        /// <summary>
        /// True when the symbol is written by the author of the type: not compiler-synthesised and declared in a
        /// hand-written syntax tree of this compilation. Members that live only in generated parts of a partial type
        /// (designer / XAML-generated code, source generators) are not "student-authored" and are excluded from every
        /// class-level measurement, symmetrically with how the analyzer host already skips generated trees.
        /// </summary>
        public bool IsAuthored(ISymbol symbol) =>
            !symbol.IsImplicitlyDeclared &&
            symbol.DeclaringSyntaxReferences.Any(r => _authoredTrees.Contains(r.SyntaxTree));

        /// <summary>True when the syntax tree contains a hand-written declaration of this type.</summary>
        public bool IsAuthoredTree(SyntaxTree tree) => _authoredTrees.Contains(tree);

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
