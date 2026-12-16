using Demant.Interface.Hardware.Audiometer;

namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

public interface IToneSwitch
{
	bool Mute { get; set; }

	bool ToneSwitch { get; set; }

	ToneSwitchMode Mode { get; set; }

	int ToneSwitchTime { get; set; }

	void SetToneSwitchWhenDone(bool privateToneSwitch);

	void SetToneSwitchAndMode(bool toneSwitch, ToneSwitchMode toneSwitchMode);
}
