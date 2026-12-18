using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using Microsoft.CodeAnalysis.Operations;
using System;
using System.Collections.Generic;

namespace CodeMetricsAnalyzer.Analyzers
{
    public static class MetricsHelper
    {
        public static bool HasConditionalLogic(IOperation operation) => DecisionPoints(operation) > 0;

        /// <summary>
        /// Number of decision points (conditional control-flow branches) introduced by this single operation.
        /// <para>
        /// COUNTING CONVENTION (project convention, documented in docs/research/METRIC_CONVENTIONS.md): every construct
        /// that creates a conditional branch counts +1, so that equivalent spellings of the same logic score the same:
        /// <c>if</c>/<c>?:</c>, loops, non-default <c>case</c> labels and switch-expression arms, <c>catch</c>,
        /// <c>??</c> and <c>??=</c>, <c>?.</c>, <c>&amp;&amp;</c>/<c>||</c>, the pattern combinators <c>and</c>/<c>or</c>,
        /// and every guard (<c>when</c> on a case label, switch-expression arm or catch filter). An unconditional
        /// catch-all (<c>default</c>, <c>_</c>, <c>var x</c>) and negation (<c>not</c>) do not count.
        /// </para>
        /// </summary>
        public static int DecisionPoints(IOperation operation)
        {
            switch (operation.Kind)
            {
                // Switch-expression arm: the unguarded catch-all arm (`_ =>`, `var x =>`) is the
                // "else"/default path and, like a switch statement's `default`, is not a decision point.
                // A guard is an additional, separate decision.
                case OperationKind.SwitchExpressionArm:
                    var arm = (ISwitchExpressionArmOperation)operation;
                    return (IsCatchAllPattern(arm.Pattern) ? 0 : 1) + (arm.Guard != null ? 1 : 0);

                case OperationKind.CatchClause:
                    return 1 + (((ICatchClauseOperation)operation).Filter != null ? 1 : 0);

                case OperationKind.Coalesce:
                case OperationKind.CoalesceAssignment:
                case OperationKind.Conditional:
                case OperationKind.ConditionalAccess:
                case OperationKind.Loop:
                    return 1;

                // Count case clauses except default — default is the "else" path in McCabe's model.
                // An unguarded catch-all label (`case var x:`) is the same default path.
                case OperationKind.CaseClause:
                    if (operation is IDefaultCaseClauseOperation)
                        return 0;
                    if (operation is IPatternCaseClauseOperation patternClause)
                        return (IsCatchAllPattern(patternClause.Pattern) ? 0 : 1) + (patternClause.Guard != null ? 1 : 0);
                    return 1;

                case OperationKind.BinaryOperator:
                    var binaryOp = (IBinaryOperation)operation;
                    return binaryOp.OperatorKind == BinaryOperatorKind.ConditionalAnd ||
                           binaryOp.OperatorKind == BinaryOperatorKind.ConditionalOr ? 1 : 0;

                // `x is > 0 and < 10` / `x is 5 or 6`: the pattern forms of && / ||.
                case OperationKind.BinaryPattern:
                    return 1;

                default:
                    return 0;
            }
        }

        /// <summary>
        /// True for patterns that match every value: the discard pattern `_` and the `var x` declaration pattern.
        /// </summary>
        private static bool IsCatchAllPattern(IPatternOperation pattern)
        {
            if (pattern is IDiscardPatternOperation)
                return true;

            return pattern is IDeclarationPatternOperation declaration && declaration.MatchesNull;
        }

        public static int CalculateCyclomaticComplexity(IOperation operationRoot)
        {
            // Baseline +1 for an executable body
            int cyclomaticComplexity = 1;

            foreach (var op in operationRoot.DescendantsAndSelf())
            {
                if (op.IsImplicit)
                    continue;

                cyclomaticComplexity += DecisionPoints(op);
            }

            return cyclomaticComplexity;
        }

        public static double CalculateHalsteadVolume(IOperation rootOperation)
        {
            var distinctOperators = new HashSet<string>(StringComparer.Ordinal);
            var distinctOperands = new HashSet<string>(StringComparer.Ordinal);
            int totalOperators = 0;
            int totalOperands = 0;

            foreach (var operation in rootOperation.DescendantsAndSelf())
            {
                if (operation.IsImplicit)
                    continue;

                if (TryGetOperator(operation, out var operatorText))
                {
                    distinctOperators.Add(operatorText);
                    totalOperators++;
                }

                if (TryGetOperand(operation, out var operandText))
                {
                    distinctOperands.Add(operandText);
                    totalOperands++;
                }
            }

            int n1 = distinctOperators.Count;
            int n2 = distinctOperands.Count;
            int N1 = totalOperators;
            int N2 = totalOperands;

            int vocabulary = n1 + n2;
            int length = N1 + N2;

            if (vocabulary == 0 || length == 0)
                return 0;

            return length * Math.Log(vocabulary, 2);
        }

        private static bool TryGetOperator(IOperation operation, out string operatorText)
        {
            switch (operation)
            {
                case IBinaryOperation binary:
                    operatorText = binary.OperatorKind.ToString();
                    return true;

                case IUnaryOperation unary:
                    operatorText = unary.OperatorKind.ToString();
                    return true;

                case IConditionalOperation _:
                    operatorText = "?:";
                    return true;

                case ICoalesceOperation _:
                    operatorText = "??";
                    return true;

                case IInvocationOperation invocation:
                    operatorText = invocation.TargetMethod.Name;
                    return true;

                case IAssignmentOperation assignment:
                    operatorText = assignment.Kind.ToString();
                    return true;

                case IIncrementOrDecrementOperation incDec:
                    operatorText = incDec.Kind.ToString();
                    return true;

                case ILoopOperation loop:
                    operatorText = loop.LoopKind.ToString();
                    return true;

                case IBranchOperation branch:
                    operatorText = branch.BranchKind.ToString();
                    return true;

                case IReturnOperation _:
                    operatorText = "return";
                    return true;

                default:
                    operatorText = string.Empty;
                    return false;
            }
        }

        private static bool TryGetOperand(IOperation operation, out string operandText)
        {
            switch (operation)
            {
                case ILocalReferenceOperation local:
                    operandText = local.Local.Name;
                    return true;

                case IParameterReferenceOperation parameter:
                    operandText = parameter.Parameter.Name;
                    return true;

                case IFieldReferenceOperation field:
                    operandText = field.Field.Name;
                    return true;

                case IPropertyReferenceOperation property:
                    operandText = property.Property.Name;
                    return true;

                case ILiteralOperation literal:
                    operandText = literal.ConstantValue.HasValue && literal.ConstantValue.Value != null
                        ? literal.ConstantValue.Value.ToString()
                        : "null";
                    return true;

                default:
                    operandText = string.Empty;
                    return false;
            }
        }

        /// <summary>
        /// Counts logical lines of code (executable statements) for a method, constructor, or
        /// property accessor body — matching Visual Studio's definition, which excludes blank
        /// lines, comments, and braces.
        /// </summary>
        public static int CalculateLinesOfCode(SyntaxNode memberNode)
        {
            BlockSyntax body = null;
            bool hasExpressionBody = false;

            switch (memberNode)
            {
                case MethodDeclarationSyntax m:
                    body = m.Body;
                    hasExpressionBody = m.ExpressionBody != null;
                    break;
                case ConstructorDeclarationSyntax c:
                    body = c.Body;
                    hasExpressionBody = c.ExpressionBody != null;
                    break;
                case AccessorDeclarationSyntax a:
                    body = a.Body;
                    hasExpressionBody = a.ExpressionBody != null;
                    break;
            }

            if (body != null)
            {
                int count = 0;
                foreach (var node in body.DescendantNodes())
                {
                    if (node is StatementSyntax && !(node is BlockSyntax))
                        count++;
                }
                return Math.Max(1, count);
            }

            return hasExpressionBody ? 1 : 0;
        }

        /// <summary>
        /// Collects instance field and property accesses from within an operation tree,
        /// restricted to members of <paramref name="containingType"/>.
        /// This is used by LCOM analyzers instead of DataFlowAnalysis, which does not
        /// see auto-property backing fields accessed through property syntax.
        /// </summary>
        public static void CollectMemberAccesses(
            IOperation rootOperation,
            HashSet<ISymbol> accessedMembers,
            INamedTypeSymbol containingType)
            => CollectMemberAccesses(rootOperation, accessedMembers, containingType, isTracked: null);

        /// <param name="isTracked">
        /// Optional filter deciding which members of the type participate in the measurement (the analyzers
        /// pass "written by the author": generated parts of a partial type are not part of the student's design).
        /// </param>
        public static void CollectMemberAccesses(
            IOperation rootOperation,
            HashSet<ISymbol> accessedMembers,
            INamedTypeSymbol containingType,
            System.Func<ISymbol, bool> isTracked)
        {
            foreach (var op in rootOperation.DescendantsAndSelf())
            {
                if (op is IFieldReferenceOperation fieldRef)
                {
                    if (!fieldRef.Field.IsStatic &&
                        !fieldRef.Field.IsImplicitlyDeclared &&
                        (isTracked == null || isTracked(fieldRef.Field)) &&
                        SymbolEqualityComparer.Default.Equals(
                            fieldRef.Field.ContainingType.OriginalDefinition,
                            containingType.OriginalDefinition))
                    {
                        accessedMembers.Add(fieldRef.Field.OriginalDefinition);
                    }
                }
                else if (op is IPropertyReferenceOperation propRef)
                {
                    if (!propRef.Property.IsStatic &&
                        !propRef.Property.IsIndexer &&
                        !propRef.Property.IsImplicitlyDeclared &&
                        (isTracked == null || isTracked(propRef.Property)) &&
                        SymbolEqualityComparer.Default.Equals(
                            propRef.Property.ContainingType.OriginalDefinition,
                            containingType.OriginalDefinition))
                    {
                        accessedMembers.Add(propRef.Property.OriginalDefinition);
                    }
                }
            }
        }

        /// <summary>
        /// Returns the count of instance members (non-static explicit fields + non-static
        /// non-indexer properties) that are tracked for LCOM calculations.
        /// Auto-property backing fields (IsImplicitlyDeclared) are excluded to avoid
        /// double-counting alongside their corresponding property.
        /// </summary>
        public static int GetTrackedMemberCount(INamedTypeSymbol typeSymbol)
            => GetTrackedMemberCount(typeSymbol, isTracked: null);

        /// <param name="isTracked">Optional filter (see <see cref="CollectMemberAccesses(IOperation, HashSet{ISymbol}, INamedTypeSymbol, System.Func{ISymbol, bool})"/>).</param>
        public static int GetTrackedMemberCount(INamedTypeSymbol typeSymbol, System.Func<ISymbol, bool> isTracked)
        {
            int count = 0;
            foreach (var member in typeSymbol.GetMembers())
            {
                if (isTracked != null && !isTracked(member))
                    continue;

                if (member is IFieldSymbol field && !field.IsStatic && !field.IsImplicitlyDeclared)
                    count++;
                else if (member is IPropertySymbol property && !property.IsStatic && !property.IsIndexer
                         && !property.IsImplicitlyDeclared)
                    // IsImplicitlyDeclared excludes the synthesised record EqualityContract property;
                    // positional-record properties (X in `record P(int X)`) are real data members and stay.
                    count++;
            }
            return count;
        }
    }
}
