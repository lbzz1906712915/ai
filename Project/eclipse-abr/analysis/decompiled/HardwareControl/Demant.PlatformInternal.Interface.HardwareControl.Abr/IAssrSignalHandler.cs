using System.Collections.Generic;
using Demant.Interface.Hardware.Assr.Settings;

namespace Demant.PlatformInternal.Interface.HardwareControl.Abr;

public interface IAssrSignalHandler
{
	int SignalLength { get; }

	byte[] GetSound(int channel, int bufferSize);

	void SetNewSignal(Signal signal);

	int ActiveChannels();

	Dictionary<int, Signal> Signals();
}
