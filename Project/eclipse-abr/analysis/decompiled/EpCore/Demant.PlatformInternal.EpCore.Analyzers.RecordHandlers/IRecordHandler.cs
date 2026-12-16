using System;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Analyzers.RecordHandlers;

public interface IRecordHandler
{
	int SampleLength { get; set; }

	event Action<EegData[]> NewData;

	void Reset();

	void AddNewData(EegData[] eegDatas);
}
