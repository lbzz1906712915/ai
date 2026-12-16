using System;
using Demant.Interface.Hardware.Ep.Settings;
using Ia.MessageBus;

namespace Demant.PlatformInternal.EpCore.Analyzers.RecordHandlers;

public static class RecordHandlerFactory : Object
{
	public static IRecordHandler CreateRecordHandler(RecordHandlerType recordHandler, Broker broker = null, Signal signal = null, int sampleLength = 1000)
	{
		//IL_002f: Unknown result type (might be due to invalid IL or missing references)
		return recordHandler switch
		{
			RecordHandlerType.NormalRecordHandler => new RecordHandler(), 
			RecordHandlerType.SimpleRecordHandler => new RecordHandlerSimple(), 
			RecordHandlerType.MessageBoxRecordHandler => new RecordHandlerMessageBus(broker, signal, sampleLength), 
			_ => throw new ArgumentOutOfRangeException(), 
		};
	}
}
