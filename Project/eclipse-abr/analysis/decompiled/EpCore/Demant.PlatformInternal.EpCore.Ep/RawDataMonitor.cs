using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.Interface.Hardware;
using Demant.Interface.Hardware.Auxiliary.Definitions;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;
using Demant.Interface.Hardware.Ep;
using Demant.Interface.Hardware.Ep.Data;
using Demant.Interface.Hardware.Ep.Definitions;
using Demant.Interface.Hardware.Ep.Settings;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;
using Demant.PlatformInternal.Interface.HardwareControl.Hardware;

namespace Demant.PlatformInternal.EpCore.Ep;

internal class RawDataMonitor : Object, IRawDataMonitor, IMonitorActivity
{
	[Serializable]
	[CompilerGenerated]
	private sealed class _003C_003Ec : Object
	{
		public static readonly _003C_003Ec _003C_003E9 = new _003C_003Ec();

		public static Action _003C_003E9__3_0;

		public static Action _003C_003E9__3_1;

		public static Action<RawEegData> _003C_003E9__3_2;

		public static Func<SingleChannelPreAmplifierSettings, bool> _003C_003E9__4_0;

		public static Func<SingleChannelPreAmplifierSettings, PreAmplifierGain> _003C_003E9__4_1;

		internal void _003C_002Ector_003Eb__3_0()
		{
		}

		internal void _003C_002Ector_003Eb__3_1()
		{
		}

		internal void _003C_002Ector_003Eb__3_2(RawEegData _003Cp0_003E)
		{
		}

		internal bool _003CStart_003Eb__4_0(SingleChannelPreAmplifierSettings s)
		{
			return s.Channel != PreAmplifierChannel.None;
		}

		internal PreAmplifierGain _003CStart_003Eb__4_1(SingleChannelPreAmplifierSettings s)
		{
			return s.Gain;
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass31_0 : Object
	{
		public PreAmplifierChannel channel;

		internal bool _003CGetRawEegDataSingle_003Eb__0(EegData e)
		{
			//IL_0001: Unknown result type (might be due to invalid IL or missing references)
			//IL_0006: Unknown result type (might be due to invalid IL or missing references)
			Nullable<PreAmplifierChannel> preAmplifierChannel = e.PreAmplifierChannel;
			PreAmplifierChannel preAmplifierChannel2 = channel;
			return (preAmplifierChannel.GetValueOrDefault() == preAmplifierChannel2) & preAmplifierChannel.HasValue;
		}
	}

	private readonly IRawEeg rawEeg;

	private readonly IPreAmplifierSetup preAmplifierSetup;

	private readonly IModuleControl moduleControl;

	[CompilerGenerated]
	private Action m_Started;

	[CompilerGenerated]
	private Action m_Stopped;

	[CompilerGenerated]
	private Action<RawEegData> m_RawData;

	[field: CompilerGenerated]
	public bool IsRunning
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		private set;
	}

	public IEnumerable<MeasurementGroup> SupportedGroups
	{
		get
		{
			MeasurementGroup[] array = new MeasurementGroup[3];
			RuntimeHelpers.InitializeArray((Array)(object)array, (RuntimeFieldHandle)/*OpCode not supported: LdMemberToken*/);
			return (IEnumerable<MeasurementGroup>)(object)array;
		}
	}

	[field: CompilerGenerated]
	public MaxVoltage MaxVoltage
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		set;
	}

	[field: CompilerGenerated]
	public RawDataMonitorSettings Settings
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		set;
	}

	public event Action Started
	{
		[CompilerGenerated]
		add
		{
			//IL_0010: Unknown result type (might be due to invalid IL or missing references)
			//IL_0016: Expected O, but got Unknown
			Action val = this.m_Started;
			Action val2;
			do
			{
				val2 = val;
				Action val3 = (Action)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action>(ref this.m_Started, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			//IL_0010: Unknown result type (might be due to invalid IL or missing references)
			//IL_0016: Expected O, but got Unknown
			Action val = this.m_Started;
			Action val2;
			do
			{
				val2 = val;
				Action val3 = (Action)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action>(ref this.m_Started, val3, val2);
			}
			while (val != val2);
		}
	}

	public event Action Stopped
	{
		[CompilerGenerated]
		add
		{
			//IL_0010: Unknown result type (might be due to invalid IL or missing references)
			//IL_0016: Expected O, but got Unknown
			Action val = this.m_Stopped;
			Action val2;
			do
			{
				val2 = val;
				Action val3 = (Action)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action>(ref this.m_Stopped, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			//IL_0010: Unknown result type (might be due to invalid IL or missing references)
			//IL_0016: Expected O, but got Unknown
			Action val = this.m_Stopped;
			Action val2;
			do
			{
				val2 = val;
				Action val3 = (Action)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action>(ref this.m_Stopped, val3, val2);
			}
			while (val != val2);
		}
	}

	public event Action<RawEegData> RawData
	{
		[CompilerGenerated]
		add
		{
			Action<RawEegData> val = this.m_RawData;
			Action<RawEegData> val2;
			do
			{
				val2 = val;
				Action<RawEegData> val3 = (Action<RawEegData>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<RawEegData>>(ref this.m_RawData, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<RawEegData> val = this.m_RawData;
			Action<RawEegData> val2;
			do
			{
				val2 = val;
				Action<RawEegData> val3 = (Action<RawEegData>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<RawEegData>>(ref this.m_RawData, val3, val2);
			}
			while (val != val2);
		}
	}

	public RawDataMonitor(IRawEeg rawEeg, IPreAmplifierSetup preAmplifierSetup, IModuleControl moduleControl)
	{
		//IL_0015: Unknown result type (might be due to invalid IL or missing references)
		//IL_001a: Unknown result type (might be due to invalid IL or missing references)
		//IL_0020: Expected O, but got Unknown
		//IL_003a: Unknown result type (might be due to invalid IL or missing references)
		//IL_003f: Unknown result type (might be due to invalid IL or missing references)
		//IL_0045: Expected O, but got Unknown
		object obj = _003C_003Ec._003C_003E9__3_0;
		if (obj == null)
		{
			Action val = delegate
			{
			};
			_003C_003Ec._003C_003E9__3_0 = val;
			obj = (object)val;
		}
		this.Started = (Action)obj;
		object obj2 = _003C_003Ec._003C_003E9__3_1;
		if (obj2 == null)
		{
			Action val2 = delegate
			{
			};
			_003C_003Ec._003C_003E9__3_1 = val2;
			obj2 = (object)val2;
		}
		this.Stopped = (Action)obj2;
		this.RawData = delegate
		{
		};
		Settings = RawDataMonitorSettings.Default;
		((Object)this)._002Ector();
		this.rawEeg = rawEeg;
		this.preAmplifierSetup = preAmplifierSetup;
		this.moduleControl = moduleControl;
		rawEeg.NewData += OnNewData;
	}

	public void Start()
	{
		//IL_0022: Unknown result type (might be due to invalid IL or missing references)
		//IL_009b: Unknown result type (might be due to invalid IL or missing references)
		moduleControl.Enter(ModuleType.Abr);
		preAmplifierSetup.Setup(RejectionSettings.Default, Settings.PreAmplifierSettings.AmplifierChannels);
		PreAmplifierGain[] preAmplifierGains = Enumerable.ToArray<PreAmplifierGain>(Enumerable.Select<SingleChannelPreAmplifierSettings, PreAmplifierGain>(Enumerable.Where<SingleChannelPreAmplifierSettings>((IEnumerable<SingleChannelPreAmplifierSettings>)(object)Settings.PreAmplifierSettings.SingleChannelPreAmplifierSettings, (Func<SingleChannelPreAmplifierSettings, bool>)((SingleChannelPreAmplifierSettings s) => s.Channel != PreAmplifierChannel.None)), (Func<SingleChannelPreAmplifierSettings, PreAmplifierGain>)((SingleChannelPreAmplifierSettings s) => s.Gain)));
		rawEeg.Start(Settings.PreAmplifierSettings.AmplifierChannels, preAmplifierGains);
		IsRunning = true;
		this.Started.Invoke();
	}

	public void Stop()
	{
		IsRunning = false;
		rawEeg.Stop();
		this.Stopped.Invoke();
	}

	private void OnNewData(EegData[] eegDatas)
	{
		this.RawData.Invoke(new RawEegData(GetRawEegDataSingle(eegDatas, Settings.PreAmplifierSettings.Left), GetRawEegDataSingle(eegDatas, Settings.PreAmplifierSettings.Right), GetRawEegDataSingle(eegDatas, Settings.PreAmplifierSettings.Auxiliary1), GetRawEegDataSingle(eegDatas, Settings.PreAmplifierSettings.Auxiliary2), 2.0833333333333333E-05));
	}

	private static RejectionReason GetRejectionReason(EegData eegData)
	{
		//IL_0001: Unknown result type (might be due to invalid IL or missing references)
		//IL_0006: Unknown result type (might be due to invalid IL or missing references)
		//IL_0011: Unknown result type (might be due to invalid IL or missing references)
		//IL_0016: Unknown result type (might be due to invalid IL or missing references)
		if (!eegData.Rejected.HasValue || !eegData.Rejected.Value)
		{
			return RejectionReason.Accepted;
		}
		return RejectionReason.MaximumLevel;
	}

	private RawEegDataSingle GetRawEegDataSingle(EegData[] eegDatas, PreAmplifierChannel channel)
	{
		//IL_0049: Unknown result type (might be due to invalid IL or missing references)
		_003C_003Ec__DisplayClass31_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass31_0();
		CS_0024_003C_003E8__locals0.channel = channel;
		EegData[] array = Enumerable.ToArray<EegData>(Enumerable.Where<EegData>((IEnumerable<EegData>)(object)eegDatas, (Func<EegData, bool>)delegate(EegData e)
		{
			//IL_0001: Unknown result type (might be due to invalid IL or missing references)
			//IL_0006: Unknown result type (might be due to invalid IL or missing references)
			Nullable<PreAmplifierChannel> preAmplifierChannel = e.PreAmplifierChannel;
			PreAmplifierChannel channel2 = CS_0024_003C_003E8__locals0.channel;
			return (preAmplifierChannel.GetValueOrDefault() == channel2) & preAmplifierChannel.HasValue;
		}));
		if (!Enumerable.Any<EegData>((IEnumerable<EegData>)(object)array))
		{
			return null;
		}
		EegData eegData = Enumerable.First<EegData>((IEnumerable<EegData>)(object)array);
		return new RawEegDataSingle(eegData.Data, GetRejectionReason(eegData), CS_0024_003C_003E8__locals0.channel, eegData.Timestamp);
	}
}
