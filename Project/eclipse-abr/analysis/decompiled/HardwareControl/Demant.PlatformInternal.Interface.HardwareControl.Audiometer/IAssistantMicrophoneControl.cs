using Demant.PlatformInternal.Interface.HardwareControl.Hardware;

namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

public interface IAssistantMicrophoneControl : IInput
{
	double Level { get; set; }

	bool SoundOn { get; set; }

	bool Supported { get; }
}
