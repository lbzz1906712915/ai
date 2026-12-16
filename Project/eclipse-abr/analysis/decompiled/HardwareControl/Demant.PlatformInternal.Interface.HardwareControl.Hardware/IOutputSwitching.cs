using Demant.Interface.Hardware.Definitions;

namespace Demant.PlatformInternal.Interface.HardwareControl.Hardware;

public interface IOutputSwitching
{
	Ear IpsiSide { get; }

	OutputTransducer OutputTransducer { get; }

	void Setup(Ear ipsiSide, OutputTransducer outputTransducer, OutputTransducer maskingTransducer);

	void Reset();
}
