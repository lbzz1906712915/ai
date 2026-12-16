using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.PlatformInternal.EpCore.Algorithms.Fmpi;
using Demant.PlatformInternal.EpCore.AveragingMethods;

namespace Demant.PlatformInternal.EpCore.Analyzers;

internal static class AnalyzerFactory : Object
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass0_0 : Object
	{
		public AnalyzerSettings settings;

		internal IAnalyzer _003CCreateAnalyzers_003Eb__0(AnalyzerType analyzerType)
		{
			//IL_0074: Unknown result type (might be due to invalid IL or missing references)
			return analyzerType switch
			{
				AnalyzerType.BufferSplitter => new BufferSplitter(), 
				AnalyzerType.CorrelationAnalyzer => new CorrelationAnalyzer(), 
				AnalyzerType.MergedRejection => new MergedRejection(), 
				AnalyzerType.RejectionSkip => new RejectionSkip(), 
				AnalyzerType.SinglePointAnalyzer => new SinglePointsAnalyzer(), 
				AnalyzerType.SweepCounting => new SweepCounting(), 
				AnalyzerType.FmpiDetector => new FmpiDetector(settings), 
				AnalyzerType.AverageCalculator => AveragingMethodFactory.CreateAverageMethod(settings), 
				_ => throw new ArgumentOutOfRangeException(), 
			};
		}
	}

	public static IAnalyzer[] CreateAnalyzers(AnalyzerType[] analyzerTypes, AnalyzerSettings settings)
	{
		_003C_003Ec__DisplayClass0_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass0_0();
		CS_0024_003C_003E8__locals0.settings = settings;
		return Enumerable.ToArray<IAnalyzer>(Enumerable.Select<AnalyzerType, IAnalyzer>((IEnumerable<AnalyzerType>)(object)analyzerTypes, (Func<AnalyzerType, IAnalyzer>)((AnalyzerType analyzerType) => analyzerType switch
		{
			AnalyzerType.BufferSplitter => new BufferSplitter(), 
			AnalyzerType.CorrelationAnalyzer => new CorrelationAnalyzer(), 
			AnalyzerType.MergedRejection => new MergedRejection(), 
			AnalyzerType.RejectionSkip => new RejectionSkip(), 
			AnalyzerType.SinglePointAnalyzer => new SinglePointsAnalyzer(), 
			AnalyzerType.SweepCounting => new SweepCounting(), 
			AnalyzerType.FmpiDetector => new FmpiDetector(CS_0024_003C_003E8__locals0.settings), 
			AnalyzerType.AverageCalculator => AveragingMethodFactory.CreateAverageMethod(CS_0024_003C_003E8__locals0.settings), 
			_ => throw new ArgumentOutOfRangeException(), 
		})));
	}
}
