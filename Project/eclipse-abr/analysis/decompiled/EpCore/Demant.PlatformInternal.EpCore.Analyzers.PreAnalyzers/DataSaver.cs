using System;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Analyzers.PreAnalyzers;

internal class DataSaver : Object, IPreAnalyzer
{
	public EegData[] Process(EegData[] analyzerData)
	{
		return analyzerData;
	}

	public void Reset()
	{
	}
}
