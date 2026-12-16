namespace Demant.PlatformInternal.Interface.HardwareControl.Abr;

public interface IAssrControlMeasurement
{
	void SetSettings(AssrUserControlSettings settings);

	void Start();

	void Stop();
}
