using Demant.Interface.Hardware.Ep.Settings;

namespace Demant.PlatformInternal.Interface.HardwareControl.Abr;

public interface IMultiBandSignalHandler
{
	int SignalLength { get; }

	byte[] GetSound(int bufferSize, uint requestBuffer);

	bool SetNewSignal(Signal signal, bool alternating);

	Signal[] Signals();

	int GetMasterLevel();
}
