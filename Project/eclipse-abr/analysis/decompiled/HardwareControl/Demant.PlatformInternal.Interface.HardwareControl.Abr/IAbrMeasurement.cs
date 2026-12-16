namespace Demant.PlatformInternal.Interface.HardwareControl.Abr;

public interface IAbrMeasurement
{
	void SetSettings(AbrUserControlSettings settings);

	void Start();

	void Stop();
}
