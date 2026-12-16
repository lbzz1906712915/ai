using System;

namespace Demant.PlatformInternal.EpCore.Analyzers;

public static class HighLowPassFilterFactory : Object
{
	public static IHighLowPassFilter CreateFilter(double highPassFrequency, double lowPassFrequency, double sampleRate = 48000.0)
	{
		return new HighLowPassFilter(highPassFrequency, lowPassFrequency, sampleRate);
	}
}
