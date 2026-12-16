using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;

namespace Demant.PlatformInternal.EpCore.Analyzers.PreAnalyzers;

internal static class PreAnalyzerFactory : Object
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass0_0 : Object
	{
		public PreAnalyzerSettings settings;

		internal IPreAnalyzer _003CCreatePreAnalyzers_003Eb__0(PreAnalyzerType preAnalyzerType)
		{
			//IL_009f: Unknown result type (might be due to invalid IL or missing references)
			return preAnalyzerType switch
			{
				PreAnalyzerType.HighPassFilter => new HighPassFilter(settings.HighPassFilter, settings.UseForDetectorBranch), 
				PreAnalyzerType.LowPassFilter => new LowPassFilter(settings.LowPassFilter, settings.UseForDetectorBranch), 
				PreAnalyzerType.HighPassSingleShotFilter => new HighPassSingleShotFilter(settings.HighPassFilter, settings.UseForDetectorBranch), 
				PreAnalyzerType.LowPassSingleShotFilter => new LowPassSingleShotFilter(settings.LowPassFilter, settings.UseForDetectorBranch), 
				PreAnalyzerType.DataSaver => new DataSaver(), 
				_ => throw new ArgumentOutOfRangeException(), 
			};
		}
	}

	public static IPreAnalyzer[] CreatePreAnalyzers(PreAnalyzerType[] preAnalyzerTypes, PreAnalyzerSettings settings)
	{
		_003C_003Ec__DisplayClass0_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass0_0();
		CS_0024_003C_003E8__locals0.settings = settings;
		return Enumerable.ToArray<IPreAnalyzer>(Enumerable.Select<PreAnalyzerType, IPreAnalyzer>((IEnumerable<PreAnalyzerType>)(object)preAnalyzerTypes, (Func<PreAnalyzerType, IPreAnalyzer>)((PreAnalyzerType preAnalyzerType) => preAnalyzerType switch
		{
			PreAnalyzerType.HighPassFilter => new HighPassFilter(CS_0024_003C_003E8__locals0.settings.HighPassFilter, CS_0024_003C_003E8__locals0.settings.UseForDetectorBranch), 
			PreAnalyzerType.LowPassFilter => new LowPassFilter(CS_0024_003C_003E8__locals0.settings.LowPassFilter, CS_0024_003C_003E8__locals0.settings.UseForDetectorBranch), 
			PreAnalyzerType.HighPassSingleShotFilter => new HighPassSingleShotFilter(CS_0024_003C_003E8__locals0.settings.HighPassFilter, CS_0024_003C_003E8__locals0.settings.UseForDetectorBranch), 
			PreAnalyzerType.LowPassSingleShotFilter => new LowPassSingleShotFilter(CS_0024_003C_003E8__locals0.settings.LowPassFilter, CS_0024_003C_003E8__locals0.settings.UseForDetectorBranch), 
			PreAnalyzerType.DataSaver => new DataSaver(), 
			_ => throw new ArgumentOutOfRangeException(), 
		})));
	}
}
