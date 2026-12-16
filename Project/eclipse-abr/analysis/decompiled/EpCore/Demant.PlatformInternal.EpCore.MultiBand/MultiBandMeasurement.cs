using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.CommonTools.Collections;
using Demant.Interface.Hardware;
using Demant.Interface.Hardware.Ep.MultiBand;
using Demant.PlatformInternal.EpCore.TestManagement;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.MultiBand;

internal class MultiBandMeasurement : Object, IMultiBandMeasurement, IMeasurement
{
	private readonly TestPlanner testPlanner;

	private readonly IRawEeg rawEeg;

	[CompilerGenerated]
	private Action<int> m_EndMeasurement;

	[field: CompilerGenerated]
	public bool IsRunning
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public MultiBandTestSettings Settings
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		set;
	}

	public IEnumerable<ISingleMultiBandTest> Queued => (IEnumerable<ISingleMultiBandTest>)(object)Enumerable.ToArray<ISingleMultiBandTest>((IEnumerable<ISingleMultiBandTest>)testPlanner.QueuedTests);

	public IEnumerable<ISingleMultiBandTest> Started => (IEnumerable<ISingleMultiBandTest>)(object)Enumerable.ToArray<ISingleMultiBandTest>((IEnumerable<ISingleMultiBandTest>)testPlanner.StartedTests);

	public event Action<int> EndMeasurement
	{
		[CompilerGenerated]
		add
		{
			Action<int> val = this.m_EndMeasurement;
			Action<int> val2;
			do
			{
				val2 = val;
				Action<int> val3 = (Action<int>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<int>>(ref this.m_EndMeasurement, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<int> val = this.m_EndMeasurement;
			Action<int> val2;
			do
			{
				val2 = val;
				Action<int> val3 = (Action<int>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<int>>(ref this.m_EndMeasurement, val3, val2);
			}
			while (val != val2);
		}
	}

	public MultiBandMeasurement(TestPlanner testPlanner, IRawEeg rawEeg)
	{
		this.testPlanner = testPlanner;
		this.rawEeg = rawEeg;
	}

	public void Start()
	{
		//IL_0000: Unknown result type (might be due to invalid IL or missing references)
		throw new NotImplementedException();
	}

	public void Stop()
	{
		//IL_0000: Unknown result type (might be due to invalid IL or missing references)
		throw new NotImplementedException();
	}

	public bool GetFeatureSupported(string name)
	{
		return false;
	}

	public void Pause()
	{
		//IL_0000: Unknown result type (might be due to invalid IL or missing references)
		throw new NotImplementedException();
	}

	public void Resume()
	{
		//IL_0000: Unknown result type (might be due to invalid IL or missing references)
		throw new NotImplementedException();
	}

	public ISingleMultiBandTest CreateTest(MultiBandTestSettings settings)
	{
		return testPlanner.Created(new SingleMultiBandTest(settings));
	}

	public void ForceStart(ISingleMultiBandTest test)
	{
		testPlanner.ForceStart(test);
	}

	public void QueuedStart(ISingleMultiBandTest test)
	{
		testPlanner.QueuedStart(test);
	}

	public void Stop(ISingleMultiBandTest test)
	{
		testPlanner.DequeueOrStop(test.Settings).ForEach<ISingleMultiBandTest>((Action<ISingleMultiBandTest>)SingleMultiBandTest.Stop);
	}

	public bool CanStart(MultiBandTestSettings testSettings)
	{
		return testPlanner.CanStart(testSettings);
	}
}
