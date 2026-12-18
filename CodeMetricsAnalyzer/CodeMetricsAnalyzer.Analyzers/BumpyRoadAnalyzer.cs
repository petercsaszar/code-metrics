using System;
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
using Microsoft.CodeAnalysis.Text;

namespace CodeMetricsAnalyzer.Analyzers
{
    [DiagnosticAnalyzer(LanguageNames.CSharp)]
    public sealed class BumpyRoadAnalyzer : MethodAnalyzer
    {
        // A "bump" starts when logic is nested at least two levels deep.
        private const int MinimumBumpDepth = 2;

        public BumpyRoadAnalyzer(AnalyzerConfiguration config, IMetricsSink sink = null) : base(config, sink)
        {
        }

        public override ImmutableArray<DiagnosticDescriptor> SupportedDiagnostics
            => ImmutableArray.Create(DiagnosticDescriptors.BumpyRoadRule);

        protected override string MetricName => MetricNames.BumpyRoad;
        protected override string MetricDiagnosticId => DiagnosticIdentifiers.BumpyRoad;

        protected override void AnalyzeMethod(SyntaxNodeAnalysisContext context)
        {
            var entity = Entity(context);

            if (!TryGetMemberComponents(context.Node,
                    out var identifier, out var body, out _, out _))
            {
                RecordNoBody(context, entity);
                return;
            }

            // Expression-bodied members and empty blocks contain no statements, hence no nesting:
            // their score is a valid zero (not "not applicable").
            if (body == null || body.Statements.Count == 0)
            {
                RecordValue(entity, 0, Attrs("bump_count", 0, "bump_area", 0, "raw_score", 0));
                return;
            }

            var entries = new List<StatementEntry>();
            CollectStatements(body, currentDepth: 0, entries);

            var bumps = entries.Count == 0 ? new List<BumpRegion>() : DetectBumps(entries);
            if (bumps.Count == 0)
            {
                RecordValue(entity, 0, Attrs("bump_count", 0, "bump_area", 0, "raw_score", 0));
                return;
            }

            double score = CalculateBumpyRoadScore(bumps, out double area, out double rawScore);

            // raw_score is the value BEFORE the saturation cap at 10, so saturation can be quantified offline.
            RecordValue(entity, score, Attrs("bump_count", bumps.Count, "bump_area", area, "raw_score", rawScore));

            if (score > _config.BumpyRoadAnalysis.BumpynessThreshold)
            {
                ReportDiagnostics(
                    context,
                    DiagnosticDescriptors.BumpyRoadRule,
                    identifier.GetLocation(),
                    identifier.Text,
                    Math.Round(score, 2));
            }
        }

        private static void CollectStatements(
            StatementSyntax statement,
            int currentDepth,
            List<StatementEntry> result)
        {
            switch (statement)
            {
                case BlockSyntax block:
                    foreach (var child in block.Statements)
                        CollectStatements(child, currentDepth, result);
                    break;

                case IfStatementSyntax ifStatement:
                    AddStatement(result, ifStatement, currentDepth + 1, isControl: true, startsBumpCandidate: true);
                    CollectStatements(ifStatement.Statement, currentDepth + 1, result);

                    if (ifStatement.Else != null)
                    {
                        // FIX: else-if chains are kept at the same logical nesting level
                        // as the original if, not incremented further. This reflects the
                        // CodeScene model where else-if is a single decision branch, not
                        // true additional nesting.
                        if (ifStatement.Else.Statement is IfStatementSyntax elseIf)
                            CollectStatements(elseIf, currentDepth, result);
                        else
                            CollectStatements(ifStatement.Else.Statement, currentDepth + 1, result);
                    }
                    break;

                case ForStatementSyntax forStatement:
                    AddStatement(result, forStatement, currentDepth + 1, isControl: true, startsBumpCandidate: true);
                    CollectStatements(forStatement.Statement, currentDepth + 1, result);
                    break;

                case ForEachStatementSyntax forEachStatement:
                    AddStatement(result, forEachStatement, currentDepth + 1, isControl: true, startsBumpCandidate: true);
                    CollectStatements(forEachStatement.Statement, currentDepth + 1, result);
                    break;

                case WhileStatementSyntax whileStatement:
                    AddStatement(result, whileStatement, currentDepth + 1, isControl: true, startsBumpCandidate: true);
                    CollectStatements(whileStatement.Statement, currentDepth + 1, result);
                    break;

                case DoStatementSyntax doStatement:
                    AddStatement(result, doStatement, currentDepth + 1, isControl: true, startsBumpCandidate: true);
                    CollectStatements(doStatement.Statement, currentDepth + 1, result);
                    break;

                case SwitchStatementSyntax switchStatement:
                    AddStatement(result, switchStatement, currentDepth + 1, isControl: true, startsBumpCandidate: true);
                    foreach (var section in switchStatement.Sections)
                    {
                        foreach (var child in section.Statements)
                            CollectStatements(child, currentDepth + 1, result);
                    }
                    break;

                case TryStatementSyntax tryStatement:
                    // FIX: try, catch, and finally all increment depth consistently.
                    // Previously try and finally were collected at currentDepth while
                    // catch was at currentDepth + 1, which was asymmetric and wrong.
                    CollectStatements(tryStatement.Block, currentDepth + 1, result);

                    foreach (var catchClause in tryStatement.Catches)
                        CollectStatements(catchClause.Block, currentDepth + 1, result);

                    if (tryStatement.Finally != null)
                        CollectStatements(tryStatement.Finally.Block, currentDepth + 1, result);
                    break;

                // Block-structured statements that are not branches or loops (using, lock, checked,
                // unsafe, fixed, labeled) add no nesting of their own, exactly like a plain block:
                // wrapping statements in them must not change their depth. Previously they fell into
                // the default branch below and everything inside them was invisible to the metric.
                case UsingStatementSyntax usingStatement:
                    CollectStatements(usingStatement.Statement, currentDepth, result);
                    break;

                case LockStatementSyntax lockStatement:
                    CollectStatements(lockStatement.Statement, currentDepth, result);
                    break;

                case CheckedStatementSyntax checkedStatement:
                    CollectStatements(checkedStatement.Block, currentDepth, result);
                    break;

                case UnsafeStatementSyntax unsafeStatement:
                    CollectStatements(unsafeStatement.Block, currentDepth, result);
                    break;

                case FixedStatementSyntax fixedStatement:
                    CollectStatements(fixedStatement.Statement, currentDepth, result);
                    break;

                case LabeledStatementSyntax labeledStatement:
                    CollectStatements(labeledStatement.Statement, currentDepth, result);
                    break;

                default:
                    AddStatement(result, statement, currentDepth, isControl: false, startsBumpCandidate: false);
                    break;
            }
        }

        private static void AddStatement(
            List<StatementEntry> result,
            StatementSyntax statement,
            int depth,
            bool isControl,
            bool startsBumpCandidate)
        {
            result.Add(new StatementEntry(
                statement,
                depth,
                isControl,
                startsBumpCandidate,
                statement.Span));
        }

        /// <summary>
        /// Regions are defined on the syntax tree, not on source lines, so the score does not depend on how
        /// statements are laid out. A region is an outermost control statement with depth >= 2 (an "anchor")
        /// together with every statement inside it whose depth is >= 2. Syntax spans either nest or are
        /// disjoint, so anchors nested in an earlier anchor already belong to its region (this replaces the
        /// former line-overlap merging) and sibling regions are never merged by sharing a source line.
        /// </summary>
        private static List<BumpRegion> DetectBumps(List<StatementEntry> statements)
        {
            var anchors = statements
                .Where(s => s.StartsBumpCandidate && s.Depth >= MinimumBumpDepth)
                .OrderBy(s => s.Span.Start)
                .ThenByDescending(s => s.Span.End)
                .ToList();

            var bumps = new List<BumpRegion>();

            foreach (var anchor in anchors)
            {
                if (bumps.Any(b => b.Span.Contains(anchor.Span)))
                    continue;

                var bump = new BumpRegion(anchor.Span);
                bump.Statements.AddRange(statements.Where(s =>
                    s.Depth >= MinimumBumpDepth && anchor.Span.Contains(s.Span)));
                bumps.Add(bump);
            }

            return bumps;
        }

        private static double CalculateBumpyRoadScore(List<BumpRegion> bumps)
            => CalculateBumpyRoadScore(bumps, out _, out _);

        private static double CalculateBumpyRoadScore(List<BumpRegion> bumps, out double area, out double rawScore)
        {
            area = 0;
            rawScore = 0;
            if (bumps.Count == 0)
                return 0;

            double total = 0;

            foreach (var bump in bumps)
            {
                // Area under the nesting curve: every statement in the region contributes
                // (depth - (MinimumBumpDepth - 1)), i.e. depth 2 contributes 1, depth 3 contributes 2, ...
                // Each statement counts once, independent of the lines it occupies. For code with one
                // statement per line this equals the former per-line maximum-depth sum.
                total += bump.Statements.Sum(statement => statement.Depth - (MinimumBumpDepth - 1));
            }

            // Use log scaling for the multi-bump penalty instead of a fixed step
            // increment. This keeps the penalty continuous and avoids the discrete
            // jumps of (bumps.Count - 1) * 4 that created score bands in the distribution.
            area = total;
            total *= 1.0 + Math.Log(bumps.Count);

            // Normalize to 0–10 so config thresholds are intuitive.
            // Reference worst realistic case: 3 bumps, avg depth 3, 15 lines each
            //   → area per bump = 15 lines * (3 - (2-1)) = 15 * 2 = 30
            //   → total area    = 3 * 30 = 90
            //   → log penalty   = 90 * (1 + ln(3)) ≈ 90 * 2.099 ≈ 189
            //   → normalized    = 10.0
            const double referenceScore = 189.0;
            rawScore = (total / referenceScore) * 10.0;
            return Math.Min(10.0, rawScore);
        }

        private sealed class StatementEntry
        {
            public StatementEntry(
                StatementSyntax statement,
                int depth,
                bool isControl,
                bool startsBumpCandidate,
                TextSpan span)
            {
                Statement = statement;
                Depth = depth;
                IsControl = isControl;
                StartsBumpCandidate = startsBumpCandidate;
                Span = span;
            }

            public StatementSyntax Statement { get; }
            public int Depth { get; }
            public bool IsControl { get; }
            public bool StartsBumpCandidate { get; }
            public TextSpan Span { get; }
        }

        private sealed class BumpRegion
        {
            public BumpRegion(TextSpan span)
            {
                Span = span;
            }

            public TextSpan Span { get; }
            public List<StatementEntry> Statements { get; } = new List<StatementEntry>();
        }
    }
}
