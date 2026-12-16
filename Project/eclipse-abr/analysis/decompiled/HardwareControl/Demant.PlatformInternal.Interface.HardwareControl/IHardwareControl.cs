using System;
using System.Collections.Generic;

namespace Demant.PlatformInternal.Interface.HardwareControl;

public interface IHardwareControl
{
	bool Connected { get; }

	object ActiveMeasurement { get; set; }

	event Action<IHardwareControl> ConnectionEstablished;

	void Connect();

	void Disconnect();

	IEnumerable<Type> GetSupportedInterfaces();

	T GetControlInterface<T>();

	void AddCalibrationsTypes(IEnumerable<Type> types);
}
