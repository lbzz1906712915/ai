using System;

namespace Demant.PlatformInternal.Interface.HardwareControl.Hardware;

public interface IWaveFileControl
{
	double Gain { get; set; }

	Action<byte[], byte[]> RequestSound { set; }

	event Action<int> PlayingPositionChanged;

	void Start();

	void Stop();

	void Pause();

	void WaitForEnd();
}
