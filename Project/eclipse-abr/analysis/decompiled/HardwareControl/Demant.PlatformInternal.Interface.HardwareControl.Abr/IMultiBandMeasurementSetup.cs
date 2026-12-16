using Demant.Interface.Hardware.Definitions;
using Demant.Interface.Hardware.Ep.Settings;

namespace Demant.PlatformInternal.Interface.HardwareControl.Abr;

public interface IMultiBandMeasurementSetup
{
	int SampleLength { get; }

	void Setup(RejectionSettings rejectionSettings, IMultiBandSignalHandler signalHandlerLeft, IMultiBandSignalHandler signalHandlerRight, short signalFormat);

	void SetupMultiBuffer(Ear earSide, short virtualChannels);

	void Reset();
}
