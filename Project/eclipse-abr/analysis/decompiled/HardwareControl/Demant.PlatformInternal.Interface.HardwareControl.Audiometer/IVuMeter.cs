using Demant.PlatformInternal.Interface.HardwareControl.Hardware;

namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

public interface IVuMeter
{
	bool Active { get; set; }

	event VuMeterDataDelegate VuMeterData;

	void SetAnalogInput(IInput input, IOutput userOutput);

	void SetWaveFileInput(SignalType fileChannel, IOutput userOutput);
}
