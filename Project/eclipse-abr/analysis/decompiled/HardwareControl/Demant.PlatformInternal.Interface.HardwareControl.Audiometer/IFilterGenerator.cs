using System.Collections.Generic;

namespace Demant.PlatformInternal.Interface.HardwareControl.Audiometer;

public interface IFilterGenerator
{
	ISignalFilter GenerateSignalFilter(Dictionary<int, double> audiogram, int order, Dictionary<int, double> retSpl, double maxSpl);
}
