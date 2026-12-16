using System;
using System.Collections.Generic;
using Demant.CommonTools.InversionOfControl;
using Demant.PlatformInternal.EpCore.Analyzers;
using Demant.PlatformInternal.EpCore.Analyzers.RecordHandlers;
using Ia.MessageBus;

namespace Demant.PlatformInternal.EpCore.Registration;

public static class EpCorePrivateTypeMaps : Object
{
	public static IEnumerable<ValueTuple<bool, Type, object>> Get()
	{
		//IL_0008: Unknown result type (might be due to invalid IL or missing references)
		//IL_000d: Unknown result type (might be due to invalid IL or missing references)
		//IL_0014: Unknown result type (might be due to invalid IL or missing references)
		//IL_0019: Unknown result type (might be due to invalid IL or missing references)
		//IL_0020: Unknown result type (might be due to invalid IL or missing references)
		//IL_0025: Unknown result type (might be due to invalid IL or missing references)
		//IL_002c: Unknown result type (might be due to invalid IL or missing references)
		//IL_0031: Unknown result type (might be due to invalid IL or missing references)
		//IL_0038: Unknown result type (might be due to invalid IL or missing references)
		//IL_003d: Unknown result type (might be due to invalid IL or missing references)
		//IL_0044: Unknown result type (might be due to invalid IL or missing references)
		//IL_0049: Unknown result type (might be due to invalid IL or missing references)
		//IL_0050: Unknown result type (might be due to invalid IL or missing references)
		//IL_0055: Unknown result type (might be due to invalid IL or missing references)
		return (IEnumerable<ValueTuple<bool, Type, object>>)(object)new ValueTuple<bool, Type, object>[7]
		{
			Map.CreateSingle<RecordHandler>(),
			Map.CreateSingle<Broker>(),
			Map.CreateMulti<AnalyzerManager>(),
			Map.CreateMulti<BufferSplitter>(),
			Map.CreateMulti<MergedRejection>(),
			Map.CreateMulti<CorrelationAnalyzer>(),
			Map.CreateMulti<SinglePointsAnalyzer>()
		};
	}
}
