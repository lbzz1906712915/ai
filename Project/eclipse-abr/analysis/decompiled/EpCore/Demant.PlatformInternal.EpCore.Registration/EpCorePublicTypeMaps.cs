using System;
using System.Collections.Generic;

namespace Demant.PlatformInternal.EpCore.Registration;

public static class EpCorePublicTypeMaps : Object
{
	public static IEnumerable<ValueTuple<bool, Type, object>> Get()
	{
		return (IEnumerable<ValueTuple<bool, Type, object>>)(object)Array.Empty<ValueTuple<bool, Type, object>>();
	}
}
