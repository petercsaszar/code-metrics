using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Reflection;
using CodeMetricsAnalyzer.Analyzers.Configurations;

namespace CodeMetricsAnalyzer.Commands.Analyze
{
    /// <summary>
    /// Flattens the effective <see cref="AnalyzerConfiguration"/> (section -> setting -> value) so it can be
    /// written into the XML export, and reports the version of the running tool.
    /// </summary>
    internal static class ConfigurationSnapshot
    {
        public static IReadOnlyDictionary<string, IReadOnlyDictionary<string, string>> Create(AnalyzerConfiguration configuration)
        {
            var result = new SortedDictionary<string, IReadOnlyDictionary<string, string>>(StringComparer.Ordinal);

            foreach (var sectionProperty in typeof(AnalyzerConfiguration).GetProperties(BindingFlags.Public | BindingFlags.Instance))
            {
                var section = sectionProperty.GetValue(configuration);
                if (section == null)
                    continue;

                var settings = new SortedDictionary<string, string>(StringComparer.Ordinal);
                foreach (var setting in section.GetType().GetProperties(BindingFlags.Public | BindingFlags.Instance))
                {
                    // MinimumFieldCount is a legacy alias of MinimumMemberCount; export the canonical name only.
                    if (setting.Name == "MinimumFieldCount" || setting.GetIndexParameters().Length != 0)
                        continue;

                    settings[setting.Name] = Convert.ToString(setting.GetValue(section), CultureInfo.InvariantCulture) ?? string.Empty;
                }

                result[sectionProperty.Name] = settings;
            }

            return result;
        }

        /// <summary>SHA-256 (lower-case hex) of the canonical JSON of the snapshot (sections and settings sorted by name).</summary>
        public static string Hash(IReadOnlyDictionary<string, IReadOnlyDictionary<string, string>> snapshot)
        {
            var canonical = new SortedDictionary<string, SortedDictionary<string, string>>(StringComparer.Ordinal);
            foreach (var section in snapshot)
                canonical[section.Key] = new SortedDictionary<string, string>(
                    section.Value.ToDictionary(kv => kv.Key, kv => kv.Value), StringComparer.Ordinal);

            var json = System.Text.Json.JsonSerializer.Serialize(canonical);
            var bytes = System.Security.Cryptography.SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(json));
            return Convert.ToHexString(bytes).ToLowerInvariant();
        }

        public static string GetAnalyzerVersion()
        {
            var assembly = Assembly.GetEntryAssembly() ?? typeof(ConfigurationSnapshot).Assembly;
            var informational = assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion;
            return informational ?? assembly.GetName().Version?.ToString() ?? "unknown";
        }
    }
}
