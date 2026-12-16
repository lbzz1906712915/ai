namespace Demant.PlatformInternal.Interface.HardwareControl.Hardware;

public interface IInput
{
	int Index { get; }

	MicrophoneInput Input { get; set; }

	double InputDamping { get; set; }

	void SetHardwareCalibration(short offset, double gain, short thd);
}
