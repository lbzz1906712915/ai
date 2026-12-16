namespace Demant.PlatformInternal.Interface.HardwareControl.Hardware;

public interface IHardwareControlCalibration
{
	void SetInputCalibration(int index, short offset, double gain, short thd);

	void SetOutputCalibration(int index, short offset, double gain, short thd);
}
