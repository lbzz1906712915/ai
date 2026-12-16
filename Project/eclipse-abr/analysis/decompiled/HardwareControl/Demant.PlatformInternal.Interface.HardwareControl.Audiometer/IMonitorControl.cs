using System.Reflection;

namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

[DefaultMember("Item")]
public interface IMonitorControl
{
	bool On { get; set; }

	double Level { get; set; }

	bool this[int index] { get; set; }

	event LevelChangedDelegate LevelChanged;

	void SetHardwareCalibration(short offset, double gain, short thd);
}
