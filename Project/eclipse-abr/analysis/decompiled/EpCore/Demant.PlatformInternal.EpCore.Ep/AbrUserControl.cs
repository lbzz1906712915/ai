using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;
using Demant.PlatformInternal.Interface.HardwareControl.Hardware;

namespace Demant.PlatformInternal.EpCore.Ep;

public class AbrUserControl : Object
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass8_0 : Object
	{
		public object user;

		internal bool _003CStop_003Eb__0(object item)
		{
			return item == user;
		}
	}

	private readonly List<object> users = new List<object>();

	private readonly IInputSwitching inputSwitching;

	private readonly IOutputSwitching outputSwitching;

	private readonly IAbrMeasurement abrMeasurement;

	private readonly IModuleControl moduleControl;

	private readonly IPreAmplifierControl preAmplifierControl;

	[field: CompilerGenerated]
	public int NumberOfActiveInputs
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		private set;
	}

	[field: CompilerGenerated]
	public AbrUserControlSettings Settings
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		set;
	}

	public AbrUserControl(IInputSwitching inputSwitching, IOutputSwitching outputSwitching, IAbrMeasurement abrMeasurement, IModuleControl moduleControl, IPreAmplifierControl preAmplifierControl)
	{
		this.inputSwitching = inputSwitching;
		this.outputSwitching = outputSwitching;
		this.abrMeasurement = abrMeasurement;
		this.moduleControl = moduleControl;
		this.preAmplifierControl = preAmplifierControl;
	}

	public void Start(object user)
	{
		//IL_002c: Unknown result type (might be due to invalid IL or missing references)
		//IL_0031: Unknown result type (might be due to invalid IL or missing references)
		//IL_0054: Unknown result type (might be due to invalid IL or missing references)
		users.Add(user);
		moduleControl.Enter(ModuleType.Abr);
		if (Settings != null)
		{
			NumberOfActiveInputs = Settings.PreAmplifierSettings.AmplifierChannels.GetValueOrDefault().NumberOfChannels();
			inputSwitching.Setup(Settings.PreAmplifierSettings.AmplifierChannels);
			preAmplifierControl.Setup(Settings.PreAmplifierSettings);
			abrMeasurement.SetSettings(Settings);
		}
		abrMeasurement.Start();
	}

	public void Stop(object user)
	{
		_003C_003Ec__DisplayClass8_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass8_0();
		CS_0024_003C_003E8__locals0.user = user;
		outputSwitching.Reset();
		users.RemoveAll((Predicate<object>)((object item) => item == CS_0024_003C_003E8__locals0.user));
		if (!Enumerable.Any<object>((IEnumerable<object>)(object)users))
		{
			abrMeasurement.Stop();
			inputSwitching.Reset();
		}
	}

	public void SetOutputLevel(int level)
	{
	}
}
