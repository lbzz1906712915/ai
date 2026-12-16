using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.PlatformInternal.EpCore.Data;
using Demant.PlatformInternal.EpCore.MathTools;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Analyzers;

public class CorrelationAnalyzer : Object, IAnalyzer
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass1_0 : Object
	{
		public CorrelationAnalyzer _003C_003E4__this;

		public AnalyzerData analyzerData;

		internal double _003CProcess_003Eb__0(EegData a, int i)
		{
			return _003C_003E4__this.statisticsTools.Correlation(a.Data, analyzerData.BBuffer.EegDatas[i].Data);
		}
	}

	private readonly StatisticsTools statisticsTools = new StatisticsTools();

	public AnalyzerData Process(AnalyzerData analyzerData)
	{
		_003C_003Ec__DisplayClass1_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass1_0();
		CS_0024_003C_003E8__locals0._003C_003E4__this = this;
		CS_0024_003C_003E8__locals0.analyzerData = analyzerData;
		return CS_0024_003C_003E8__locals0.analyzerData.SetCorrelation(Enumerable.ToArray<double>(Enumerable.Select<EegData, double>((IEnumerable<EegData>)(object)CS_0024_003C_003E8__locals0.analyzerData.ABuffer.EegDatas, (Func<EegData, int, double>)((EegData a, int i) => CS_0024_003C_003E8__locals0._003C_003E4__this.statisticsTools.Correlation(a.Data, CS_0024_003C_003E8__locals0.analyzerData.BBuffer.EegDatas[i].Data)))));
	}

	public void Reset()
	{
	}
}
