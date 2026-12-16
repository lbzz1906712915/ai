using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.CommonTools.Collections;
using Demant.CommonTools.Threading;
using Demant.Interface.Hardware.Assr.Data;
using Demant.Interface.Hardware.Ep.MultiBand;
using Demant.PlatformInternal.EpCore.MultiBand;

namespace Demant.PlatformInternal.EpCore.TestManagement;

internal class TestPlanner : Object, IDisposable
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass14_0 : Object
	{
		public TestPlanner _003C_003E4__this;

		public ISingleMultiBandTest test;

		internal void _003CCreated_003Eb__0(Response _)
		{
			_003C_003E4__this.StartedTests.Remove(test);
			_003C_003E4__this.notifyStopped.Invoke(test);
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass15_0 : Object
	{
		public ISingleMultiBandTest test;

		internal bool _003CForceStart_003Eb__0(ISingleMultiBandTest existingTest)
		{
			return IsConflicting(existingTest.Settings, test.Settings);
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass18_0 : Object
	{
		public MultiBandTestSettings testSettings;

		internal bool _003CCanStart_003Eb__0(ISingleMultiBandTest existingTest)
		{
			return IsConflicting(existingTest.Settings, testSettings);
		}
	}

	private readonly SimpleThread simpleThread;

	public Action<ISingleMultiBandTest> notifyStarted;

	public Action<ISingleMultiBandTest> notifyStopped;

	public Action<ISingleMultiBandTest> notifyForceStopped;

	internal static Func<ManualResetEvent, bool> WaitAction = (ManualResetEvent quitEvent) => !((WaitHandle)quitEvent).WaitOne(100);

	[field: CompilerGenerated]
	internal TestCollection QueuedTests
	{
		[CompilerGenerated]
		get;
	} = new TestCollection();


	[field: CompilerGenerated]
	internal TestCollection StartedTests
	{
		[CompilerGenerated]
		get;
	} = new TestCollection();


	public TestPlanner()
		: this(SingleMultiBandTest.Start, SingleMultiBandTest.Stop)
	{
	}

	internal TestPlanner(Action<ISingleMultiBandTest> notifyStarted, Action<ISingleMultiBandTest> notifyForceStopped)
	{
		this.notifyStarted = notifyStarted;
		this.notifyForceStopped = notifyForceStopped;
		simpleThread = new SimpleThread("ASSR test planner thread", MainLoop, (ThreadPriority)1);
	}

	public void Start()
	{
		simpleThread.Start();
	}

	public void Stop()
	{
		simpleThread.Stop();
		QueuedTests.Clear();
		StartedTests.Clear();
	}

	public ISingleMultiBandTest Created(ISingleMultiBandTest test)
	{
		_003C_003Ec__DisplayClass14_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass14_0();
		CS_0024_003C_003E8__locals0._003C_003E4__this = this;
		CS_0024_003C_003E8__locals0.test = test;
		CS_0024_003C_003E8__locals0.test.Ended += delegate
		{
			CS_0024_003C_003E8__locals0._003C_003E4__this.StartedTests.Remove(CS_0024_003C_003E8__locals0.test);
			CS_0024_003C_003E8__locals0._003C_003E4__this.notifyStopped.Invoke(CS_0024_003C_003E8__locals0.test);
		};
		return CS_0024_003C_003E8__locals0.test;
	}

	public void ForceStart(ISingleMultiBandTest test)
	{
		_003C_003Ec__DisplayClass15_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass15_0();
		CS_0024_003C_003E8__locals0.test = test;
		((IEnumerable<ISingleMultiBandTest>)(object)Enumerable.ToArray<ISingleMultiBandTest>(Enumerable.Where<ISingleMultiBandTest>((IEnumerable<ISingleMultiBandTest>)StartedTests, (Func<ISingleMultiBandTest, bool>)((ISingleMultiBandTest existingTest) => IsConflicting(existingTest.Settings, CS_0024_003C_003E8__locals0.test.Settings))))).ForEach<ISingleMultiBandTest>((Action<ISingleMultiBandTest>)ForceStop);
		QueuedStart(CS_0024_003C_003E8__locals0.test);
	}

	public void QueuedStart(ISingleMultiBandTest test)
	{
		QueuedTests.Add(test);
	}

	public IEnumerable<ISingleMultiBandTest> DequeueOrStop(MultiBandTestSettings settings)
	{
		QueuedTests.RemoveEquivalent(settings);
		return StartedTests.RemoveEquivalent(settings);
	}

	public bool CanStart(MultiBandTestSettings testSettings)
	{
		_003C_003Ec__DisplayClass18_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass18_0();
		CS_0024_003C_003E8__locals0.testSettings = testSettings;
		return !Enumerable.Any<ISingleMultiBandTest>((IEnumerable<ISingleMultiBandTest>)StartedTests, (Func<ISingleMultiBandTest, bool>)((ISingleMultiBandTest existingTest) => IsConflicting(existingTest.Settings, CS_0024_003C_003E8__locals0.testSettings)));
	}

	public void Dispose()
	{
		simpleThread.Dispose();
	}

	private void MainLoop(ManualResetEvent quitEvent)
	{
		while (WaitAction.Invoke(quitEvent))
		{
			ISingleMultiBandTest singleMultiBandTest = Enumerable.FirstOrDefault<ISingleMultiBandTest>((IEnumerable<ISingleMultiBandTest>)QueuedTests, (Func<ISingleMultiBandTest, bool>)([CompilerGenerated] (ISingleMultiBandTest test) => CanStart(test.Settings)));
			if (singleMultiBandTest != null)
			{
				QueuedTests.Remove(singleMultiBandTest);
				StartedTests.Add(singleMultiBandTest);
				notifyStarted.Invoke(singleMultiBandTest);
			}
		}
	}

	private static bool IsConflicting(MultiBandTestSettings existingSettings, MultiBandTestSettings newSettings)
	{
		if (existingSettings.EarSide == newSettings.EarSide)
		{
			return existingSettings.Signal.Frequency == newSettings.Signal.Frequency;
		}
		return false;
	}

	private void ForceStop(ISingleMultiBandTest test)
	{
		StartedTests.Remove(test);
		notifyForceStopped.Invoke(test);
	}
}
