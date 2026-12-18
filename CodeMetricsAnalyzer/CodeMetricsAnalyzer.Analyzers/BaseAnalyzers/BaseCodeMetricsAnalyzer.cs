using System.Collections.Immutable;
using CodeMetricsAnalyzer.Analyzers.Configurations;
using System.Collections.Generic;
using CodeMetricsAnalyzer.Analyzers.Measurements;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.Diagnostics;

namespace CodeMetricsAnalyzer.Analyzers.BaseAnalyzers
{
    [DiagnosticAnalyzer(LanguageNames.CSharp)]
    public abstract class BaseCodeMetricsAnalyzer : DiagnosticAnalyzer
    {
        protected readonly AnalyzerConfiguration _config;
        protected readonly IMetricsSink _sink;

        /// <param name="sink">
        /// Optional. When given, EVERY measurement (also values below the diagnostic threshold, zero values,
        /// not-applicable entities and failed measurements) is recorded there, independently of diagnostics.
        /// </param>
        public BaseCodeMetricsAnalyzer(AnalyzerConfiguration config, IMetricsSink sink = null)
        {
            _config = config;
            _sink = sink;
        }

        /// <summary>snake_case metric key used in the structured export (see <see cref="MetricNames"/>).</summary>
        protected abstract string MetricName { get; }

        /// <summary>Diagnostic id of the rule that reports threshold violations of this metric.</summary>
        protected abstract string MetricDiagnosticId { get; }

        protected bool CollectsMeasurements => _sink != null;

        protected void RecordValue(EntityInfo entity, double value, IReadOnlyDictionary<string, double> attributes = null)
        {
            if (_sink == null || entity == null) return;
            _sink.Record(new MetricMeasurement
            {
                Entity = entity, Metric = MetricName, DiagnosticId = MetricDiagnosticId,
                Status = MeasurementStatus.Value, Value = value, Attributes = attributes
            });
        }

        protected void RecordNotApplicable(EntityInfo entity, string reason, IReadOnlyDictionary<string, double> attributes = null)
        {
            if (_sink == null || entity == null) return;
            _sink.Record(new MetricMeasurement
            {
                Entity = entity, Metric = MetricName, DiagnosticId = MetricDiagnosticId,
                Status = MeasurementStatus.NotApplicable, Reason = reason, Attributes = attributes
            });
        }

        protected void RecordFailed(EntityInfo entity, string reason)
        {
            if (_sink == null || entity == null) return;
            _sink.Record(new MetricMeasurement
            {
                Entity = entity, Metric = MetricName, DiagnosticId = MetricDiagnosticId,
                Status = MeasurementStatus.Failed, Reason = reason
            });
        }

        protected static IReadOnlyDictionary<string, double> Attrs(params object[] keyValues)
        {
            var d = new Dictionary<string, double>();
            for (int i = 0; i + 1 < keyValues.Length; i += 2)
                d[(string)keyValues[i]] = System.Convert.ToDouble(keyValues[i + 1], System.Globalization.CultureInfo.InvariantCulture);
            return d;
        }

        public virtual void ReportDiagnostics(SyntaxNodeAnalysisContext context)
        {
        }

        protected static void ReportDiagnostics(
            SyntaxNodeAnalysisContext context,
            DiagnosticDescriptor descriptor,
            Location location,
            params object[] messageArgs)
        {
            var diagnostic = Diagnostic.Create(descriptor, location, messageArgs);
            context.ReportDiagnostic(diagnostic);
        }

        protected static void ReportDiagnostics(
            ClassAnalysisContext context,
            DiagnosticDescriptor descriptor,
            Location location,
            params object[] messageArgs)
        {
            context.ReportDiagnostic(Diagnostic.Create(descriptor, location, messageArgs));
        }
    }
}
