using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Definitions;
using Demant.Interface.Hardware.Ep.Settings;
using Ia.MessageBus.Interfaces;

namespace Demant.PlatformInternal.EpCore.Data;

public class MultiBandIndexes : Object, IMessage
{
	[field: CompilerGenerated]
	public int Channel
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public Signal Signal
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public ulong[] Indexes
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public Ear EarSide
	{
		[CompilerGenerated]
		get;
	}

	public MultiBandIndexes(int channel, IEnumerable<ulong> indexes, Signal signal, Ear earSide)
	{
		Channel = channel;
		Signal = signal;
		EarSide = earSide;
		Indexes = Enumerable.ToArray<ulong>(indexes);
	}
}
