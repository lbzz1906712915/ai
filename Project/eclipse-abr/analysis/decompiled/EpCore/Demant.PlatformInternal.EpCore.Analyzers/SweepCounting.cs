using System;
using Demant.PlatformInternal.EpCore.Data;

namespace Demant.PlatformInternal.EpCore.Analyzers;

internal class SweepCounting : Object, IAnalyzer
{
	private int rejectedSweeps;

	private int acceptedSweeps;

	private int totalSweeps;

	public AnalyzerData Process(AnalyzerData analyzerData)
	{
		if (analyzerData.IsRejected)
		{
			rejectedSweeps++;
		}
		else
		{
			acceptedSweeps++;
		}
		totalSweeps++;
		return analyzerData.SetSweepCounts(new SweepCounts(totalSweeps, acceptedSweeps, rejectedSweeps));
	}

	public void Reset()
	{
		rejectedSweeps = 0;
		acceptedSweeps = 0;
		totalSweeps = 0;
	}
}
