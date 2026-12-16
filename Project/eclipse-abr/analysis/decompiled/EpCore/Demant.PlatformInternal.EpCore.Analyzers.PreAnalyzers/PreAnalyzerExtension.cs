using System;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Analyzers.PreAnalyzers;

internal static class PreAnalyzerExtension : Object
{
	public static EegData[] ProcessOfSkip(this IPreAnalyzer preAnalyzer, EegData[] data)
	{
		if (data != null)
		{
			return preAnalyzer.Process(data);
		}
		return null;
	}
}
