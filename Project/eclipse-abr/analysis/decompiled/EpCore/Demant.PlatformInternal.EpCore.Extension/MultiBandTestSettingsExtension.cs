using System;
using Demant.Interface.Hardware.Ep.MultiBand;

namespace Demant.PlatformInternal.EpCore.Extension;

internal static class MultiBandTestSettingsExtension : Object
{
	internal static bool AreEquivalent(this MultiBandTestSettings settings1, MultiBandTestSettings settings2)
	{
		if (settings1.EarSide == settings2.EarSide && settings1.Signal.AreEquivalent(settings2.Signal))
		{
			return Math.Abs(settings1.MinResidualNoise - settings2.MinResidualNoise) < 1E-05;
		}
		return false;
	}
}
