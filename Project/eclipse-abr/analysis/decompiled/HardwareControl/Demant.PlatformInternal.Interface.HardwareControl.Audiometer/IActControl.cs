using System;

namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

public interface IActControl
{
	event Action ActSoundDownloaded;

	event ActStatusDelegate ActStatus;

	event Action<bool, bool, int> DspPatientResponse;

	void DownloadActSound();

	void SetActDelayTime(int delay, int jitter);

	void SetModulationLevel(double modulationLevel);

	void Start(bool firstSignalIsTarget = false);

	void Stop();

	void SetFilterCoefficients(int channel, double[] filterData);
}
