using System;
using Demant.PlatformInternal.EpCore.Data;

namespace Demant.PlatformInternal.EpCore.Analyzers;

internal class RejectionSkip : Object, IAnalyzer
{
	public AnalyzerData Process(AnalyzerData analyzerData)
	{
		if (!analyzerData.IsRejected)
		{
			return analyzerData;
		}
		return null;
	}

	public void Reset()
	{
	}
}
