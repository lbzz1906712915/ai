using Demant.PlatformInternal.Interface.HardwareControl.Hardware;
using Demant.PlatformInternal.Interface.HardwareControl.HitRem.Measurements;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem;

public interface IMeasurementControl
{
	double LinearizationFrequencyStep { get; }

	double GeneralReferenceLevel { get; }

	T CreateMeasurement<T>() where T : IMeasurement;

	void SetBatteryHardwareCalibration(int voltageOffset, double voltageGain, int currentOffset, double currentGain);

	int[] AssignInputs(params MicrophoneInput[] microphoneInputs);
}
