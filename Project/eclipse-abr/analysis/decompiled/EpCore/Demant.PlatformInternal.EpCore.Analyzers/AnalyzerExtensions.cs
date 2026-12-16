using System;
using Demant.PlatformInternal.EpCore.Data;

namespace Demant.PlatformInternal.EpCore.Analyzers;

internal static class AnalyzerExtensions : Object
{
	public static AnalyzerData ProcessOrSkip(this IAnalyzer analyzer, AnalyzerData data)
	{
		if (data != null)
		{
			return analyzer.Process(data);
		}
		return null;
	}
}
