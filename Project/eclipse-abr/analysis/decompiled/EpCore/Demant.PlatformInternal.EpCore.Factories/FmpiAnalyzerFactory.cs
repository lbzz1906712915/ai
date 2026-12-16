using System;
using Demant.Interface.Hardware.Ep;
using Demant.PlatformInternal.EpCore.Ep;

namespace Demant.PlatformInternal.EpCore.Factories;

public static class FmpiAnalyzerFactory : Object
{
	public static IFmpiAnalyzer CreateFmpiAnalyzer(FmpiAnalyzerSettings settings)
	{
		return new FmpiAnalyzer(settings);
	}

	public static IMergeWaveforms GetMergeWaveforms()
	{
		return new MergeWaveforms();
	}
}
