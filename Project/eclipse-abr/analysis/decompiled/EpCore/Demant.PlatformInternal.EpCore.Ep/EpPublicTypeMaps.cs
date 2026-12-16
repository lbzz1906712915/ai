using System;
using System.Collections.Generic;
using Demant.CommonTools.InversionOfControl;
using Demant.Interface.Hardware.Ep;

namespace Demant.PlatformInternal.EpCore.Ep;

public static class EpPublicTypeMaps : Object
{
	public static IEnumerable<ValueTuple<bool, Type, object>> Get()
	{
		//IL_0027: Unknown result type (might be due to invalid IL or missing references)
		//IL_002c: Unknown result type (might be due to invalid IL or missing references)
		//IL_0033: Unknown result type (might be due to invalid IL or missing references)
		//IL_0038: Unknown result type (might be due to invalid IL or missing references)
		//IL_003f: Unknown result type (might be due to invalid IL or missing references)
		//IL_0044: Unknown result type (might be due to invalid IL or missing references)
		return (IEnumerable<ValueTuple<bool, Type, object>>)(object)new ValueTuple<bool, Type, object>[3]
		{
			Map.CreateSingleFactory<IEpMeasurement, EpMeasurementFactory>((EpMeasurementFactory factory) => factory.Resolve()),
			Map.CreateSingle<IRawDataMonitor, RawDataMonitor>(),
			Map.CreateSingle<INarrowBandLatency, NarrowBandLatency>()
		};
	}
}
