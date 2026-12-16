namespace Demant.PlatformInternal.Interface.HardwareControl.Hardware;

public interface ISignalControl
{
	SignalType SignalType { get; set; }

	IInput InputChannel { get; set; }

	int Frequency { get; set; }

	int MasterChannel { get; set; }

	double WarbleFrequency { get; set; }

	double WarbleIntensity { get; set; }

	void ApplyWarble();
}
