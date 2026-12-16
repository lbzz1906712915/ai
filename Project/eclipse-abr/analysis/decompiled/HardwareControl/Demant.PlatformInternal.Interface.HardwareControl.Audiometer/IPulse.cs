using Demant.Interface.Hardware.Audiometer;

namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

public interface IPulse
{
	bool UseSharedPulsing { get; set; }

	PulseMode PulseMode { get; set; }

	PulseType PulseType { get; set; }

	int PulseOnTime { get; set; }

	int PulseOffTime { get; set; }

	int PulseDelayTime { get; set; }

	bool AmPulseOn { get; set; }

	double AmPulseLevel { get; set; }

	event PulseChangeDelegate ToneSwitchPulseChange;

	event PulseChangeDelegate AmPulseChange;

	double FindExtraLevel(PulseType pulseType, double amPulseLevel);

	void Apply();
}
