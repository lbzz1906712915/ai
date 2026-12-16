using Demant.Interface.Hardware.Audiometer;

namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

public interface IMonitorOutputControl
{
	IMonitorOutput MainMonitorOutput { get; }

	IMonitorOutput AssistantMonitorOutput { get; }
}
