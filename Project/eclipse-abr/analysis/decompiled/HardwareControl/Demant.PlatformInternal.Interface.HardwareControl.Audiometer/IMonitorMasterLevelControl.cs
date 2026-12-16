using System;

namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

public interface IMonitorMasterLevelControl
{
	bool IsOff { get; }

	void TurnOff();

	void Update(Nullable<double> level1 = default(Nullable<double>), Nullable<double> level2 = default(Nullable<double>));
}
