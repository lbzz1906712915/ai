using System;
using Demant.CommonTools.InjectionOfControl;
using Demant.CommonTools.InversionOfControl;
using Demant.Interface.Hardware.Ep;
using Demant.PlatformInternal.Tools.States;

namespace Demant.PlatformInternal.EpCore.Ep;

internal class EpMeasurementFactory : Object, IFactory<IEpMeasurement>
{
	private readonly TemporaryFactory temporaryFactory;

	public EpMeasurementFactory(Func<ValueTuple<Type, object>[], EpMeasurement> customResolver)
	{
		temporaryFactory = new TemporaryFactory((Func<ValueTuple<Type, object>[], object>)(object)customResolver).AddType<RunningState>();
	}

	public IEpMeasurement Resolve()
	{
		return temporaryFactory.Resolve<EpMeasurement>(Array.Empty<object>());
	}
}
