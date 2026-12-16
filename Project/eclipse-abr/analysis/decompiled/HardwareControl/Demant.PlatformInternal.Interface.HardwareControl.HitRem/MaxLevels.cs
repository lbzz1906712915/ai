using System;

namespace Demant.PlatformInternal.Interface.HardwareControl.HitRem;

public struct MaxLevels : ValueType
{
	public double MaxBroadBand;

	public double Max125Hz;

	public double Max250Hz;

	public double Max500Hz;

	public double Max750Hz;

	public double Max1000Hz;

	public double Max1500Hz;

	public double Max2000Hz;

	public double Max3000Hz;

	public double Max4000Hz;

	public double Max6000Hz;

	public double Max8000Hz;

	public static MaxLevels Default
	{
		get
		{
			MaxLevels result = default(MaxLevels);
			result.MaxBroadBand = 200.0;
			result.Max125Hz = 200.0;
			result.Max250Hz = 200.0;
			result.Max500Hz = 200.0;
			result.Max750Hz = 200.0;
			result.Max1000Hz = 200.0;
			result.Max1500Hz = 200.0;
			result.Max2000Hz = 200.0;
			result.Max3000Hz = 200.0;
			result.Max4000Hz = 200.0;
			result.Max6000Hz = 200.0;
			result.Max8000Hz = 200.0;
			return result;
		}
	}
}
