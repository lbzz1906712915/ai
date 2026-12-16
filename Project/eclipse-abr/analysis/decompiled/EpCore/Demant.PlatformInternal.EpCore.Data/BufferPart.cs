using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Data;

public class BufferPart : Object
{
	[field: CompilerGenerated]
	public EegData[] EegDatas
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public EegData IpsiData
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public EegData ContraData
	{
		[CompilerGenerated]
		get;
	}

	public BufferPart(EegData[] eegDatas)
	{
		EegDatas = eegDatas;
		IpsiData = (Enumerable.Any<EegData>((IEnumerable<EegData>)(object)eegDatas) ? eegDatas[0] : null);
		ContraData = ((eegDatas.Length >= 2) ? eegDatas[1] : null);
	}
}
