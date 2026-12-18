using CodeMetricsAnalyzer.Analyzers.Configurations;
using CodeMetricsAnalyzer.Analyzers.Measurements;
using Microsoft.CodeAnalysis.Diagnostics;
using System;
using System.Collections.Generic;
using System.Collections.Immutable;
using System.Linq;
using System.Text;
using System.Threading.Tasks;

namespace CodeMetricsAnalyzer.Analyzers
{
    public static class AnalyzerFactory
    {
        public static ImmutableArray<DiagnosticAnalyzer> CreateAnalyzers(AnalyzerConfiguration config, IMetricsSink sink = null)
        {
            return ImmutableArray.Create<DiagnosticAnalyzer>(
                new BumpyRoadAnalyzer(config, sink),
                new FunctionParameterCountAnalyzer(config, sink),
                new LCOM4Analyzer(config, sink),
                new LCOM5Analyzer(config, sink),
                new MaintainabilityIndexAnalyzer(config, sink),
                new CyclomaticComplexityAnalyzer(config, sink),
                new ClassCouplingAnalyzer(config, sink)
            );
        }
    }
}
