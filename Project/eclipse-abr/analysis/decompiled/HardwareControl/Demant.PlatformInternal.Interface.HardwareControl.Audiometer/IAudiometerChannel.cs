namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

public interface IAudiometerChannel
{
	IFilter Filter { get; }

	IPulse Pulse { get; }

	IToneSwitch ToneSwitch { get; }
}
