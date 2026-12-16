using System;

namespace Demant.PlatformInternal.EpCore.Factories;

public interface IFmpiAnalyzer
{
	event Action<Response> NewData;

	void AddEpoch(double[] ipsiA, double[] ipsiB, double[] contraA, double[] contraB);
}
