namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem;

public interface IHitRemMonitor
{
	int MonitorInputIndex { get; set; }

	int MonitorOutputIndex { get; set; }

	bool Active { get; set; }

	double Level { get; set; }

	int InputIndex { get; set; }
}
