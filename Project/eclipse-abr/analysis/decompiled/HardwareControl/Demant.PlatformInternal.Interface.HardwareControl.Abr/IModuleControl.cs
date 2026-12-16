using System;
using Demant.PlatformInternal.Interface.HardwareControl.Hardware;

namespace Demant.PlatformInternal.Interface.HardwareControl.Abr;

public interface IModuleControl
{
	void Enter(ModuleType moduleType);

	void Exit();

	void WhenEnter(ModuleType moduleType, Action action);

	void WhenExit(ModuleType moduleType, Action action);
}
