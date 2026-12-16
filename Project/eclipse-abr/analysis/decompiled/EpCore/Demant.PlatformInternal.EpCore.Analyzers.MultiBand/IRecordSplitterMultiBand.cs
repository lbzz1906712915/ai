using System;
using Demant.Interface.Hardware.Ep.MultiBand;
using Demant.PlatformInternal.EpCore.Data;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Analyzers.MultiBand;

public interface IRecordSplitterMultiBand
{
	event Action<ISingleMultiBandTest, AnalyzerData> NewAnalyzerData;

	void SplitIntoEpochs(EegData[] data);

	void AddTest(ISingleMultiBandTest test);

	void RemoveTest(ISingleMultiBandTest test);
}
