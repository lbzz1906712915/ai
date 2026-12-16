using System;
using Demant.Interface.Hardware.Ep.Settings;

namespace Demant.PlatformInternal.EpCore.Extension;

internal static class SignalExtensions : Object
{
	internal static bool AreEquivalent(this Signal signal1, Signal signal2)
	{
		if (signal1.StimulusType == signal2.StimulusType && signal1.Frequency == signal2.Frequency)
		{
			return signal1.Level == signal2.Level;
		}
		return false;
	}
}
