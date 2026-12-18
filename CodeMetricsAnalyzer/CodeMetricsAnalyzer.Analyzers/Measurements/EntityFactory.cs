using System;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;

namespace CodeMetricsAnalyzer.Analyzers.Measurements
{
    internal static class EntityFactory
    {
        public static EntityInfo ForMember(SyntaxNode node, SemanticModel model, System.Threading.CancellationToken ct)
        {
            ISymbol symbol = null;
            try { symbol = model.GetDeclaredSymbol(node, ct); }
            catch (Exception) { /* fall through to syntax-only identity */ }

            return Create(symbol, node, MemberKind(node), "method");
        }

        public static EntityInfo ForType(INamedTypeSymbol symbol, SyntaxNode declaration)
        {
            string kind;
            if (symbol.IsRecord)
                kind = symbol.TypeKind == TypeKind.Struct ? "record_struct" : "record";
            else
                kind = symbol.TypeKind == TypeKind.Struct ? "struct" : "class";
            return Create(symbol, declaration, kind, "class");
        }

        private static EntityInfo Create(ISymbol symbol, SyntaxNode node, string kind, string level)
        {
            var span = node.GetLocation().GetLineSpan();
            string id = null;
            try { id = symbol?.GetDocumentationCommentId(); }
            catch (Exception) { /* fall back below */ }
            if (string.IsNullOrEmpty(id))
                id = (symbol != null ? "X:" + symbol.ToDisplayString(SymbolDisplayFormat.CSharpErrorMessageFormat) : "X:?") +
                     "@" + span.Path + ":" + (span.StartLinePosition.Line + 1);

            return new EntityInfo
            {
                Id = id,
                Kind = kind,
                Level = level,
                Name = symbol?.Name ?? NameFromSyntax(node),
                ContainingType = symbol?.ContainingType?.ToDisplayString(SymbolDisplayFormat.CSharpErrorMessageFormat),
                FilePath = span.Path,
                StartLine = span.StartLinePosition.Line + 1,
                EndLine = span.EndLinePosition.Line + 1
            };
        }

        private static string MemberKind(SyntaxNode node)
        {
            switch (node.Kind())
            {
                case SyntaxKind.MethodDeclaration: return "method";
                case SyntaxKind.ConstructorDeclaration: return "constructor";
                case SyntaxKind.PropertyDeclaration: return "property";
                case SyntaxKind.IndexerDeclaration: return "indexer";
                default: return "accessor";
            }
        }

        private static string NameFromSyntax(SyntaxNode node)
        {
            var method = node as MethodDeclarationSyntax;
            if (method != null) return method.Identifier.Text;
            var type = node as TypeDeclarationSyntax;
            return type != null ? type.Identifier.Text : node.Kind().ToString();
        }
    }
}
