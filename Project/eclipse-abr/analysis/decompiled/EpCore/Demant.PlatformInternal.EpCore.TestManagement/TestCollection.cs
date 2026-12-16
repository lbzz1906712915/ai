using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Demant.CommonTools.Collections;
using Demant.Interface.Hardware.Ep.MultiBand;
using Demant.PlatformInternal.EpCore.Extension;

namespace Demant.PlatformInternal.EpCore.TestManagement;

internal class TestCollection : Object, IEnumerable<ISingleMultiBandTest>, IEnumerable
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass5_0 : Object
	{
		public MultiBandTestSettings settings;

		internal bool _003CFindEquivalent_003Eb__0(ISingleMultiBandTest test)
		{
			return test.Settings.AreEquivalent(settings);
		}
	}

	private readonly List<ISingleMultiBandTest> tests = new List<ISingleMultiBandTest>();

	public void Clear()
	{
		lock (tests)
		{
			tests.Clear();
		}
	}

	public void Add(ISingleMultiBandTest test)
	{
		lock (tests)
		{
			tests.Add(test);
		}
	}

	public void Remove(ISingleMultiBandTest test)
	{
		lock (tests)
		{
			tests.Remove(test);
		}
	}

	[IteratorStateMachine(/*Could not decode attribute arguments.*/)]
	public IEnumerator<ISingleMultiBandTest> GetEnumerator()
	{
		lock (tests)
		{
			Enumerator<ISingleMultiBandTest> enumerator = tests.GetEnumerator();
			try
			{
				while (enumerator.MoveNext())
				{
					yield return enumerator.Current;
				}
			}
			finally
			{
				((IDisposable)enumerator).Dispose();
			}
		}
	}

	public ISingleMultiBandTest[] FindEquivalent(MultiBandTestSettings settings)
	{
		_003C_003Ec__DisplayClass5_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass5_0();
		CS_0024_003C_003E8__locals0.settings = settings;
		lock (tests)
		{
			return Enumerable.ToArray<ISingleMultiBandTest>(Enumerable.Where<ISingleMultiBandTest>((IEnumerable<ISingleMultiBandTest>)(object)tests, (Func<ISingleMultiBandTest, bool>)((ISingleMultiBandTest test) => test.Settings.AreEquivalent(CS_0024_003C_003E8__locals0.settings))));
		}
	}

	public IEnumerable<ISingleMultiBandTest> RemoveEquivalent(MultiBandTestSettings settings)
	{
		lock (tests)
		{
			ISingleMultiBandTest[] array = FindEquivalent(settings);
			((IEnumerable<ISingleMultiBandTest>)(object)array).ForEach<ISingleMultiBandTest>((Action<ISingleMultiBandTest>)([CompilerGenerated] (ISingleMultiBandTest test) =>
			{
				tests.Remove(test);
			}));
			return (IEnumerable<ISingleMultiBandTest>)(object)array;
		}
	}

	IEnumerator IEnumerable.GetEnumerator()
	{
		return (IEnumerator)(object)GetEnumerator();
	}
}
