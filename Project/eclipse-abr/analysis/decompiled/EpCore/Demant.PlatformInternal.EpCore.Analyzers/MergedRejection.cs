using System;
using System.Collections.Generic;
using System.Linq;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.PlatformInternal.EpCore.Data;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Analyzers;

public class MergedRejection : Object, IAnalyzer
{
	public AnalyzerData Process(AnalyzerData analyzerData)
	{
		return analyzerData.SetRejectedReason(Enumerable.Any<EegData>((IEnumerable<EegData>)(object)analyzerData.RawEegDatas, (Func<EegData, bool>)delegate(EegData data)
		{
			//IL_0006: Unknown result type (might be due to invalid IL or missing references)
			//IL_000b: Unknown result type (might be due to invalid IL or missing references)
			if (data == null)
			{
				return false;
			}
			Nullable<bool> rejected = data.Rejected;
			bool flag = true;
			return (rejected.GetValueOrDefault() == flag) & rejected.HasValue;
		}) ? RejectionReason.MaximumLevel : RejectionReason.Accepted);
	}

	public void Reset()
	{
	}
}
