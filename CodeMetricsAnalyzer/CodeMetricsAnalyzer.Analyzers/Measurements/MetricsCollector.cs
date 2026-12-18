using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Linq;

namespace CodeMetricsAnalyzer.Analyzers.Measurements
{
    /// <summary>Thread-safe in-memory sink (analyzers run concurrently).</summary>
    public sealed class MetricsCollector : IMetricsSink
    {
        private readonly ConcurrentQueue<MetricMeasurement> _items = new ConcurrentQueue<MetricMeasurement>();

        public void Record(MetricMeasurement measurement)
        {
            if (measurement == null)
                throw new ArgumentNullException(nameof(measurement));
            _items.Enqueue(measurement);
        }

        /// <summary>
        /// Deterministic snapshot: one measurement per (entity id, metric). Several syntax nodes can map to one entity
        /// (a partial method's declaration and implementation parts); the most informative outcome wins
        /// (Value, then Failed, then NotApplicable), ties broken by file path and line.
        /// </summary>
        public IReadOnlyList<MetricMeasurement> Snapshot()
        {
            return _items
                .GroupBy(m => new { m.Entity.Id, m.Metric })
                .Select(g => g
                    .OrderBy(m => Rank(m.Status))
                    .ThenBy(m => m.Entity.FilePath, StringComparer.Ordinal)
                    .ThenBy(m => m.Entity.StartLine)
                    .First())
                .OrderBy(m => m.Entity.Id, StringComparer.Ordinal)
                .ThenBy(m => m.Metric, StringComparer.Ordinal)
                .ToList();
        }

        private static int Rank(MeasurementStatus status)
        {
            switch (status)
            {
                case MeasurementStatus.Value: return 0;
                case MeasurementStatus.Failed: return 1;
                default: return 2;
            }
        }
    }
}
