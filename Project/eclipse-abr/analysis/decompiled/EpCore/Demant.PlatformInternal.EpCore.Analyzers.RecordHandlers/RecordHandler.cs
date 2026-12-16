using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;
using Demant.PlatformInternal.Interface.HardwareControl.Abr;

namespace Demant.PlatformInternal.EpCore.Analyzers.RecordHandlers;

internal class RecordHandler : Object, IRecordHandler
{
	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass14_0 : Object
	{
		public EegData[] eegDatas;

		internal double[] _003CAddNewData_003Eb__3(double[] c, int i)
		{
			return Enumerable.ToArray<double>(Enumerable.Concat<double>((IEnumerable<double>)(object)c, Enumerable.Take<double>((IEnumerable<double>)(object)eegDatas[i].Data, eegDatas[i].RecordStopPositions[0] + 1)));
		}

		internal double[] _003CAddNewData_003Eb__2(double[] c, int i)
		{
			return Enumerable.ToArray<double>(Enumerable.Concat<double>((IEnumerable<double>)(object)c, (IEnumerable<double>)(object)eegDatas[i].Data));
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass14_1 : Object
	{
		public int startPosition;

		public int stopPosition;

		internal bool _003CAddNewData_003Eb__5(int d)
		{
			return d > startPosition;
		}

		internal double[] _003CAddNewData_003Eb__6(EegData d)
		{
			return Enumerable.ToArray<double>(Enumerable.Take<double>(Enumerable.Skip<double>((IEnumerable<double>)(object)d.Data, startPosition), stopPosition - startPosition + 1));
		}
	}

	[CompilerGenerated]
	private sealed class _003C_003Ec__DisplayClass15_0 : Object
	{
		public int startIdx;

		public int stopIdx;

		public int offset;

		internal bool _003CUpdateRejectionArrays_003Eb__0(int d)
		{
			if (d >= startIdx)
			{
				return d <= stopIdx;
			}
			return false;
		}

		internal int _003CUpdateRejectionArrays_003Eb__1(int p)
		{
			return p + offset;
		}

		internal bool _003CUpdateRejectionArrays_003Eb__2(int d)
		{
			if (d >= startIdx)
			{
				return d <= stopIdx;
			}
			return false;
		}

		internal int _003CUpdateRejectionArrays_003Eb__3(int p)
		{
			return p + offset;
		}

		internal bool _003CUpdateRejectionArrays_003Eb__4(int d)
		{
			if (d >= startIdx)
			{
				return d <= stopIdx;
			}
			return false;
		}

		internal int _003CUpdateRejectionArrays_003Eb__5(int p)
		{
			return p + offset;
		}
	}

	private List<double[]> currentMeasurements = new List<double[]>();

	private int[] peaks;

	private int[] timeBoxPositivePeaks;

	private int[] timeBoxNegativePeaks;

	private double emgRms;

	private bool rejected;

	private bool sampling;

	private PreAmplifierChannel[] preAmplifierChannels;

	[CompilerGenerated]
	private Action<EegData[]> m_NewData;

	[field: CompilerGenerated]
	public int SampleLength
	{
		[CompilerGenerated]
		get;
		[CompilerGenerated]
		set;
	} = 2400;


	public event Action<EegData[]> NewData
	{
		[CompilerGenerated]
		add
		{
			Action<EegData[]> val = this.m_NewData;
			Action<EegData[]> val2;
			do
			{
				val2 = val;
				Action<EegData[]> val3 = (Action<EegData[]>)(object)Delegate.Combine((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<EegData[]>>(ref this.m_NewData, val3, val2);
			}
			while (val != val2);
		}
		[CompilerGenerated]
		remove
		{
			Action<EegData[]> val = this.m_NewData;
			Action<EegData[]> val2;
			do
			{
				val2 = val;
				Action<EegData[]> val3 = (Action<EegData[]>)(object)Delegate.Remove((Delegate)(object)val2, (Delegate)(object)value);
				val = Interlocked.CompareExchange<Action<EegData[]>>(ref this.m_NewData, val3, val2);
			}
			while (val != val2);
		}
	}

	public RecordHandler()
	{
		ResetMeasurementValues();
		sampling = false;
	}

	public void Reset()
	{
		ResetMeasurementValues();
	}

	public void AddNewData(EegData[] eegDatas)
	{
		_003C_003Ec__DisplayClass14_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass14_0();
		CS_0024_003C_003E8__locals0.eegDatas = eegDatas;
		if (!Enumerable.Any<double[]>((IEnumerable<double[]>)(object)currentMeasurements) || CS_0024_003C_003E8__locals0.eegDatas.Length != currentMeasurements.Count)
		{
			ResetMeasurementValues();
			currentMeasurements = Enumerable.ToList<double[]>(Enumerable.Select<EegData, double[]>((IEnumerable<EegData>)(object)CS_0024_003C_003E8__locals0.eegDatas, (Func<EegData, double[]>)((EegData _) => Array.Empty<double>())));
		}
		preAmplifierChannels = Enumerable.ToArray<PreAmplifierChannel>(Enumerable.Select<EegData, PreAmplifierChannel>((IEnumerable<EegData>)(object)CS_0024_003C_003E8__locals0.eegDatas, (Func<EegData, PreAmplifierChannel>)((EegData e) => e.PreAmplifierChannel.GetValueOrDefault())));
		int offset = currentMeasurements[0].Length;
		if (sampling && Enumerable.Any<int>((IEnumerable<int>)(object)CS_0024_003C_003E8__locals0.eegDatas[0].RecordStopPositions))
		{
			currentMeasurements = Enumerable.ToList<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)currentMeasurements, (Func<double[], int, double[]>)((double[] c, int i) => Enumerable.ToArray<double>(Enumerable.Concat<double>((IEnumerable<double>)(object)c, Enumerable.Take<double>((IEnumerable<double>)(object)CS_0024_003C_003E8__locals0.eegDatas[i].Data, CS_0024_003C_003E8__locals0.eegDatas[i].RecordStopPositions[0] + 1))))));
			UpdateRejectionArrays(CS_0024_003C_003E8__locals0.eegDatas[0], offset, 0, CS_0024_003C_003E8__locals0.eegDatas[0].RecordStopPositions[0]);
			EegData[] array = CreateEegDataArray(CS_0024_003C_003E8__locals0.eegDatas[0].RecordStopIndexes[0]);
			if (array[0].Data.Length == SampleLength)
			{
				this.NewData?.Invoke(array);
				currentMeasurements = Enumerable.ToList<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)currentMeasurements, (Func<double[], double[]>)((double[] _) => Array.Empty<double>())));
				sampling = false;
			}
		}
		if (Enumerable.Any<int>((IEnumerable<int>)(object)CS_0024_003C_003E8__locals0.eegDatas[0].RecordStartPositions))
		{
			for (int j = 0; j < CS_0024_003C_003E8__locals0.eegDatas[0].RecordStartPositions.Length; j++)
			{
				_003C_003Ec__DisplayClass14_1 CS_0024_003C_003E8__locals1 = new _003C_003Ec__DisplayClass14_1();
				CS_0024_003C_003E8__locals1.startPosition = CS_0024_003C_003E8__locals0.eegDatas[0].RecordStartPositions[j];
				int[] array2 = Enumerable.ToArray<int>(Enumerable.Where<int>((IEnumerable<int>)(object)CS_0024_003C_003E8__locals0.eegDatas[0].RecordStopPositions, (Func<int, bool>)((int d) => d > CS_0024_003C_003E8__locals1.startPosition)));
				if (Enumerable.Any<int>((IEnumerable<int>)(object)array2))
				{
					CS_0024_003C_003E8__locals1.stopPosition = array2[0];
					sampling = false;
				}
				else
				{
					CS_0024_003C_003E8__locals1.stopPosition = CS_0024_003C_003E8__locals0.eegDatas[0].Data.Length - 1;
					sampling = true;
				}
				currentMeasurements = Enumerable.ToList<double[]>(Enumerable.Select<EegData, double[]>((IEnumerable<EegData>)(object)CS_0024_003C_003E8__locals0.eegDatas, (Func<EegData, double[]>)((EegData d) => Enumerable.ToArray<double>(Enumerable.Take<double>(Enumerable.Skip<double>((IEnumerable<double>)(object)d.Data, CS_0024_003C_003E8__locals1.startPosition), CS_0024_003C_003E8__locals1.stopPosition - CS_0024_003C_003E8__locals1.startPosition + 1)))));
				UpdateRejectionArrays(CS_0024_003C_003E8__locals0.eegDatas[0], -CS_0024_003C_003E8__locals1.startPosition, CS_0024_003C_003E8__locals1.startPosition, CS_0024_003C_003E8__locals1.stopPosition);
				if (!sampling)
				{
					EegData[] array3 = CreateEegDataArray(CS_0024_003C_003E8__locals0.eegDatas[0].RecordStopIndexes[j]);
					if (array3[0].Data.Length == SampleLength)
					{
						this.NewData?.Invoke(array3);
					}
					currentMeasurements = Enumerable.ToList<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)currentMeasurements, (Func<double[], double[]>)((double[] _) => Array.Empty<double>())));
				}
			}
		}
		else if (sampling)
		{
			currentMeasurements = Enumerable.ToList<double[]>(Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)currentMeasurements, (Func<double[], int, double[]>)((double[] c, int i) => Enumerable.ToArray<double>(Enumerable.Concat<double>((IEnumerable<double>)(object)c, (IEnumerable<double>)(object)CS_0024_003C_003E8__locals0.eegDatas[i].Data)))));
			UpdateRejectionArrays(CS_0024_003C_003E8__locals0.eegDatas[0], offset, 0, CS_0024_003C_003E8__locals0.eegDatas[0].Data.Length - 1);
		}
	}

	private void UpdateRejectionArrays(EegData eegData, int offset, int startIdx, int stopIdx)
	{
		//IL_00de: Unknown result type (might be due to invalid IL or missing references)
		//IL_00e3: Unknown result type (might be due to invalid IL or missing references)
		_003C_003Ec__DisplayClass15_0 CS_0024_003C_003E8__locals0 = new _003C_003Ec__DisplayClass15_0();
		CS_0024_003C_003E8__locals0.startIdx = startIdx;
		CS_0024_003C_003E8__locals0.stopIdx = stopIdx;
		CS_0024_003C_003E8__locals0.offset = offset;
		peaks = Enumerable.ToArray<int>(Enumerable.Concat<int>((IEnumerable<int>)(object)peaks, Enumerable.Select<int, int>(Enumerable.Where<int>((IEnumerable<int>)(object)eegData.SinglePeaks, (Func<int, bool>)((int d) => d >= CS_0024_003C_003E8__locals0.startIdx && d <= CS_0024_003C_003E8__locals0.stopIdx)), (Func<int, int>)((int p) => p + CS_0024_003C_003E8__locals0.offset))));
		timeBoxPositivePeaks = Enumerable.ToArray<int>(Enumerable.Concat<int>((IEnumerable<int>)(object)timeBoxPositivePeaks, Enumerable.Select<int, int>(Enumerable.Where<int>((IEnumerable<int>)(object)eegData.TimeBlocksPositivePeaks, (Func<int, bool>)((int d) => d >= CS_0024_003C_003E8__locals0.startIdx && d <= CS_0024_003C_003E8__locals0.stopIdx)), (Func<int, int>)((int p) => p + CS_0024_003C_003E8__locals0.offset))));
		timeBoxNegativePeaks = Enumerable.ToArray<int>(Enumerable.Concat<int>((IEnumerable<int>)(object)timeBoxNegativePeaks, Enumerable.Select<int, int>(Enumerable.Where<int>((IEnumerable<int>)(object)eegData.TimeBlocksNegativePeaks, (Func<int, bool>)((int d) => d >= CS_0024_003C_003E8__locals0.startIdx && d <= CS_0024_003C_003E8__locals0.stopIdx)), (Func<int, int>)((int p) => p + CS_0024_003C_003E8__locals0.offset))));
		emgRms += eegData.Emg.GetValueOrDefault();
		rejected = Enumerable.Any<int>((IEnumerable<int>)(object)peaks) || Enumerable.Any<int>((IEnumerable<int>)(object)timeBoxPositivePeaks) || Enumerable.Any<int>((IEnumerable<int>)(object)timeBoxNegativePeaks);
	}

	private EegData[] CreateEegDataArray(int index)
	{
		//IL_001d: Unknown result type (might be due to invalid IL or missing references)
		//IL_0034: Unknown result type (might be due to invalid IL or missing references)
		//IL_0057: Unknown result type (might be due to invalid IL or missing references)
		//IL_0088: Unknown result type (might be due to invalid IL or missing references)
		//IL_0095: Unknown result type (might be due to invalid IL or missing references)
		EegData[] array = new EegData[currentMeasurements.Count];
		for (int i = 0; i < currentMeasurements.Count; i++)
		{
			array[i] = new EegData(null, new Nullable<ulong>(0uL), currentMeasurements[i], new Nullable<bool>(rejected), (int[])(object)new Int32[1], (int[])(object)new Int32[1] { currentMeasurements[i].Length }, new Nullable<int>(0), peaks, timeBoxPositivePeaks, timeBoxNegativePeaks, (int[])(object)new Int32[1] { index }, (int[])(object)new Int32[1] { index }, new Nullable<double>(emgRms), new Nullable<PreAmplifierChannel>(preAmplifierChannels[i]));
		}
		return array;
	}

	private void ResetMeasurementValues()
	{
		currentMeasurements = new List<double[]>();
		peaks = Array.Empty<int>();
		timeBoxPositivePeaks = Array.Empty<int>();
		timeBoxNegativePeaks = Array.Empty<int>();
		emgRms = 0.0;
		sampling = false;
	}
}
