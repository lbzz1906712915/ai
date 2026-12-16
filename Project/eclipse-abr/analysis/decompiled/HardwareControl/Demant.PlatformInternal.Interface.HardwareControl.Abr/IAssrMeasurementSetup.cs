using Demant.Interface.Hardware.Assr.Settings;
using Demant.Interface.Hardware.Definitions;

namespace Demant.PlatformInternal.Interface.HardwareControl.Abr;

public interface IAssrMeasurementSetup
{
	int SampleLength { get; }

	void Setup(RejectionSettings rejectionSettings, IAssrSignalHandler signalHandlerLeft, IAssrSignalHandler signalHandlerRight, short signalFormat);

	void SetupMultiBuffer(Ear earSide, short virtualChannels);

	void Reset();
}
