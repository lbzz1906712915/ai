using System;
using Demant.Interface.Hardware.Auxiliary.Definitions;

namespace Demant.PlatformInternal.EpCore.Analyzers.PreAnalyzers;

internal static class DetectorFrequencies : Object
{
	public static HighPassFilterType GetHighPassFilter(int samples, int sampleRate)
	{
		//IL_0026: Unknown result type (might be due to invalid IL or missing references)
		return sampleRate switch
		{
			500 => HighPassFilterType.Butterworth2Hz8OrderFs500, 
			48000 => HighPassFilterType.Butterworth100Hz4Order, 
			_ => throw new ArgumentOutOfRangeException(String.Format("No filters avaliable for samplerate = {0} Hz", (object)sampleRate)), 
		};
	}

	public static LowPassFilterType GetLowPassFilter(int samples, int sampleRate)
	{
		return LowPassFilterType.Fir3000Hz;
	}
}
