namespace Demant.PlatformInternal.Interface.HardwareControl.Hardware;

public interface IDockedControl
{
	bool Docked { get; }

	void Connect();
}
