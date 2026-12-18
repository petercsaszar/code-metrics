using System.Collections.Generic;

namespace CodeMetricsAnalyzer.Analyzers.Measurements
{
    /// <summary>Outcome of attempting to measure one metric on one entity.</summary>
    public enum MeasurementStatus
    {
        /// <summary>The metric was computed; <see cref="MetricMeasurement.Value"/> is valid (zero is a valid value).</summary>
        Value,

        /// <summary>The metric is not defined for this entity (e.g. no body, fewer than two methods); see <see cref="MetricMeasurement.Reason"/>.</summary>
        NotApplicable,

        /// <summary>The measurement was attempted but threw; the value is unknown. See <see cref="MetricMeasurement.Reason"/>.</summary>
        Failed
    }

    /// <summary>The analysed entity: a method-like member or a type. Ids are stable across revisions; locations are not.</summary>
    public sealed class EntityInfo
    {
        /// <summary>
        /// Roslyn documentation-comment ID (e.g. <c>M:Ns.C.M(System.Int32)</c>, <c>T:Ns.C</c>); falls back to the display string.
        /// Unique within one project (overloads, generics, nested and partial types are distinguished); the project is added by the exporter.
        /// </summary>
        public string Id { get; set; }

        /// <summary>method | constructor | accessor | property | indexer | class | struct | record | record_struct</summary>
        public string Kind { get; set; }

        /// <summary>"method" or "class" analysis level.</summary>
        public string Level { get; set; }

        public string Name { get; set; }
        public string ContainingType { get; set; }

        // Revision-specific (do NOT use for longitudinal matching).
        public string FilePath { get; set; }
        public int StartLine { get; set; }
        public int EndLine { get; set; }
    }

    public sealed class MetricMeasurement
    {
        public EntityInfo Entity { get; set; }

        /// <summary>snake_case metric key, see <see cref="MetricNames"/>.</summary>
        public string Metric { get; set; }

        public string DiagnosticId { get; set; }
        public MeasurementStatus Status { get; set; }

        /// <summary>Unrounded metric value; meaningful only when <see cref="Status"/> is <see cref="MeasurementStatus.Value"/>.</summary>
        public double Value { get; set; }

        /// <summary>Why the measurement is not applicable / failed (machine-readable token), otherwise null.</summary>
        public string Reason { get; set; }

        /// <summary>Metric-specific inputs and context (e.g. method_count, halstead_volume) so policies can be re-applied offline.</summary>
        public IReadOnlyDictionary<string, double> Attributes { get; set; }
    }

    public static class MetricNames
    {
        public const string BumpyRoad = "bumpy_road";
        public const string ParameterCount = "parameter_count";
        public const string Lcom4 = "lcom4";
        public const string Lcom5 = "lcom5";
        public const string MaintainabilityIndex = "maintainability_index";
        public const string CyclomaticComplexity = "cyclomatic_complexity";
        public const string ClassCoupling = "class_coupling";
    }

    /// <summary>Receives every measurement the analyzers take, whether or not it violates a threshold.</summary>
    public interface IMetricsSink
    {
        void Record(MetricMeasurement measurement);
    }
}
