using System;
using System.Collections.Generic;
using Demant.CommonTools.InversionOfControl;
using Demant.PlatformInternal.EpCore.Analyzers;

namespace Demant.PlatformInternal.EpCore.Ep;

public static class EpPrivateTypeMaps : Object
{
	public static IEnumerable<ValueTuple<bool, Type, object>> Get()
	{
		//IL_0008: Unknown result type (might be due to invalid IL or missing references)
		//IL_000d: Unknown result type (might be due to invalid IL or missing references)
		//IL_0014: Unknown result type (might be due to invalid IL or missing references)
		//IL_0019: Unknown result type (might be due to invalid IL or missing references)
		return (IEnumerable<ValueTuple<bool, Type, object>>)(object)new ValueTuple<bool, Type, object>[2]
		{
			Map.CreateSelfResolver<EpMeasurement>(),
			Map.CreateSelfResolver<AnalyzerManager>()
		};
	}
}
