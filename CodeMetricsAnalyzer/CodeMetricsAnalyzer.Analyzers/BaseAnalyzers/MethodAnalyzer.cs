using System.Threading;
using CodeMetricsAnalyzer.Analyzers.Configurations;
using CodeMetricsAnalyzer.Analyzers.Measurements;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using Microsoft.CodeAnalysis.Diagnostics;
using Microsoft.CodeAnalysis.Operations;

namespace CodeMetricsAnalyzer.Analyzers.BaseAnalyzers
{
    public abstract class MethodAnalyzer : BaseCodeMetricsAnalyzer
    {
        public MethodAnalyzer(AnalyzerConfiguration config, IMetricsSink sink = null) : base(config, sink)
        {
        }

        public override void Initialize(AnalysisContext context)
        {
            context.ConfigureGeneratedCodeAnalysis(GeneratedCodeAnalysisFlags.None);
            context.EnableConcurrentExecution();
            context.RegisterSyntaxNodeAction(AnalyzeMeasured,
                SyntaxKind.MethodDeclaration,
                SyntaxKind.ConstructorDeclaration,
                SyntaxKind.GetAccessorDeclaration,
                SyntaxKind.SetAccessorDeclaration,
                SyntaxKind.InitAccessorDeclaration,
                // Expression-bodied properties/indexers (`int P => ...;`) are an accessor spelled without braces
                // and must be measured exactly like `get { return ...; }` (CC convention, 2026-12).
                SyntaxKind.PropertyDeclaration,
                SyntaxKind.IndexerDeclaration);
        }

        protected abstract void AnalyzeMethod(SyntaxNodeAnalysisContext context);

        private void AnalyzeMeasured(SyntaxNodeAnalysisContext context)
        {
            // `int P { get; set; }` / `int P { get { ... } }` are containers: their accessors are the entities.
            if (!IsMeasuredEntity(context.Node))
                return;

            if (_sink == null)
            {
                AnalyzeMethod(context);
                return;
            }

            try
            {
                AnalyzeMethod(context);
            }
            catch (System.Exception ex) when (!(ex is System.OperationCanceledException))
            {
                RecordFailed(Entity(context), ex.GetType().Name);
            }
        }

        /// <summary>False for property/indexer declarations that only wrap accessors (they are not themselves measured).</summary>
        protected static bool IsMeasuredEntity(SyntaxNode node)
        {
            switch (node)
            {
                case PropertyDeclarationSyntax property: return property.ExpressionBody != null;
                case IndexerDeclarationSyntax indexer: return indexer.ExpressionBody != null;
                default: return true;
            }
        }

        /// <summary>Entity identity of the node being analysed; null (cheaply) when no sink is attached.</summary>
        protected EntityInfo Entity(SyntaxNodeAnalysisContext context) =>
            _sink == null ? null : EntityFactory.ForMember(context.Node, context.SemanticModel, context.CancellationToken);

        /// <summary>Not-applicable record for a member without an executable body.</summary>
        protected void RecordNoBody(SyntaxNodeAnalysisContext context, EntityInfo entity) =>
            RecordNotApplicable(entity, context.Node is AccessorDeclarationSyntax ? "bodyless_accessor" : "no_body");

        /// <summary>
        /// Extracts the identifier token, body, expression-body, and parameter list from a
        /// MethodDeclaration, ConstructorDeclaration, or AccessorDeclaration node.
        /// Returns false for unrecognised nodes or accessors with no body at all.
        /// </summary>
        protected static bool TryGetMemberComponents(
            SyntaxNode node,
            out SyntaxToken identifier,
            out BlockSyntax body,
            out ArrowExpressionClauseSyntax expressionBody,
            out ParameterListSyntax parameterList)
        {
            switch (node)
            {
                case MethodDeclarationSyntax method:
                    identifier = method.Identifier;
                    body = method.Body;
                    expressionBody = method.ExpressionBody;
                    parameterList = method.ParameterList;
                    return true;

                case ConstructorDeclarationSyntax ctor:
                    identifier = ctor.Identifier;
                    body = ctor.Body;
                    expressionBody = ctor.ExpressionBody;
                    parameterList = ctor.ParameterList;
                    return true;

                case AccessorDeclarationSyntax accessor:
                    identifier = accessor.Keyword;
                    body = accessor.Body;
                    expressionBody = accessor.ExpressionBody;
                    parameterList = null;
                    return body != null || expressionBody != null;

                case PropertyDeclarationSyntax property when property.ExpressionBody != null:
                    identifier = property.Identifier;
                    body = null;
                    expressionBody = property.ExpressionBody;
                    parameterList = null;
                    return true;

                case IndexerDeclarationSyntax indexer when indexer.ExpressionBody != null:
                    identifier = indexer.ThisKeyword;
                    body = null;
                    expressionBody = indexer.ExpressionBody;
                    parameterList = null;
                    return true;

                default:
                    identifier = default(SyntaxToken);
                    body = null;
                    expressionBody = null;
                    parameterList = null;
                    return false;
            }
        }

        /// <summary>
        /// Returns the root IOperation for the body of a method, constructor, or accessor.
        /// Prefers the IMethodBodyBaseOperation API; falls back to getting the operation
        /// directly from the body or expression-body syntax node.
        /// </summary>
        protected static IOperation GetMemberOperation(
            SemanticModel model,
            SyntaxNode node,
            CancellationToken cancellationToken)
        {
            switch (node)
            {
                case MethodDeclarationSyntax method:
                {
                    var bodyOp = model.GetOperation(method, cancellationToken) as IMethodBodyOperation;
                    IOperation root = bodyOp?.BlockBody ?? (IOperation)bodyOp?.ExpressionBody;
                    if (root == null && method.Body != null)
                        root = model.GetOperation(method.Body, cancellationToken);
                    if (root == null && method.ExpressionBody?.Expression != null)
                        root = model.GetOperation(method.ExpressionBody.Expression, cancellationToken);
                    return root;
                }

                case ConstructorDeclarationSyntax ctor:
                {
                    var bodyOp = model.GetOperation(ctor, cancellationToken) as IConstructorBodyOperation;
                    IOperation root = bodyOp?.BlockBody ?? (IOperation)bodyOp?.ExpressionBody;
                    if (root == null && ctor.Body != null)
                        root = model.GetOperation(ctor.Body, cancellationToken);
                    if (root == null && ctor.ExpressionBody?.Expression != null)
                        root = model.GetOperation(ctor.ExpressionBody.Expression, cancellationToken);
                    return root;
                }

                case AccessorDeclarationSyntax accessor:
                {
                    if (accessor.Body != null)
                        return model.GetOperation(accessor.Body, cancellationToken);
                    if (accessor.ExpressionBody?.Expression != null)
                        return model.GetOperation(accessor.ExpressionBody.Expression, cancellationToken);
                    return null;
                }

                case PropertyDeclarationSyntax property when property.ExpressionBody?.Expression != null:
                    return model.GetOperation(property.ExpressionBody.Expression, cancellationToken);

                case IndexerDeclarationSyntax indexer when indexer.ExpressionBody?.Expression != null:
                    return model.GetOperation(indexer.ExpressionBody.Expression, cancellationToken);

                default:
                    return null;
            }
        }
    }
}
