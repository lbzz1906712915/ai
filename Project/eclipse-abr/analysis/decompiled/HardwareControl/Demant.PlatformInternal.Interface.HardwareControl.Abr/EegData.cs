using System;
using System.Runtime.CompilerServices;
using Demant.Interface.Hardware.Auxiliary.PreAmplifier.Definitions;
using Demant.Interface.Hardware.Ep.Definitions;

namespace Demant.PlatformInternal.Interface.HardwareControl.Abr;

public class EegData : Object
{
	[field: CompilerGenerated]
	public Nullable<ulong> Timestamp
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double[] Data
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double[] DataRecordingFilter
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public double[] DataDetectorFilter
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public Nullable<bool> Rejected
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int[] RecordStartPositions
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int[] RecordStopPositions
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public Nullable<int> Level
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int[] SinglePeaks
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int[] TimeBlocksPositivePeaks
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int[] TimeBlocksNegativePeaks
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public Nullable<double> Emg
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int[] RecordStartIndexes
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public int[] RecordStopIndexes
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public Nullable<PreAmplifierChannel> PreAmplifierChannel
	{
		[CompilerGenerated]
		get;
	}

	[field: CompilerGenerated]
	public RejectionReason RejectionReason
	{
		[CompilerGenerated]
		get;
	}

	public EegData(EegData previous, Nullable<ulong> timestamp = default(Nullable<ulong>), double[] data = null, Nullable<bool> rejected = default(Nullable<bool>), int[] recordStartPositions = null, int[] recordStopPositions = null, Nullable<int> level = default(Nullable<int>), int[] singlePeaks = null, int[] timeBlocksPositivePeaks = null, int[] timeBlocksNegativePeaks = null, int[] recordStartIndexes = null, int[] recordStopIndexes = null, Nullable<double> emg = default(Nullable<double>), Nullable<PreAmplifierChannel> preAmplifierChannel = default(Nullable<PreAmplifierChannel>), double[] dataRecordingFilter = null, double[] dataDetectorFilter = null, RejectionReason rejectionReason = RejectionReason.Accepted)
	{
		//IL_0007: Unknown result type (might be due to invalid IL or missing references)
		//IL_0008: Unknown result type (might be due to invalid IL or missing references)
		//IL_0028: Unknown result type (might be due to invalid IL or missing references)
		//IL_0029: Unknown result type (might be due to invalid IL or missing references)
		//IL_0021: Unknown result type (might be due to invalid IL or missing references)
		//IL_0017: Unknown result type (might be due to invalid IL or missing references)
		//IL_001d: Unknown result type (might be due to invalid IL or missing references)
		//IL_008a: Unknown result type (might be due to invalid IL or missing references)
		//IL_008c: Unknown result type (might be due to invalid IL or missing references)
		//IL_00ac: Unknown result type (might be due to invalid IL or missing references)
		//IL_00ad: Unknown result type (might be due to invalid IL or missing references)
		//IL_00a5: Unknown result type (might be due to invalid IL or missing references)
		//IL_009b: Unknown result type (might be due to invalid IL or missing references)
		//IL_00a1: Unknown result type (might be due to invalid IL or missing references)
		//IL_00e3: Unknown result type (might be due to invalid IL or missing references)
		//IL_00e5: Unknown result type (might be due to invalid IL or missing references)
		//IL_0107: Unknown result type (might be due to invalid IL or missing references)
		//IL_0109: Unknown result type (might be due to invalid IL or missing references)
		//IL_0100: Unknown result type (might be due to invalid IL or missing references)
		//IL_00f5: Unknown result type (might be due to invalid IL or missing references)
		//IL_00fb: Unknown result type (might be due to invalid IL or missing references)
		//IL_0187: Unknown result type (might be due to invalid IL or missing references)
		//IL_0189: Unknown result type (might be due to invalid IL or missing references)
		//IL_01ab: Unknown result type (might be due to invalid IL or missing references)
		//IL_01ad: Unknown result type (might be due to invalid IL or missing references)
		//IL_01b3: Unknown result type (might be due to invalid IL or missing references)
		//IL_01b5: Unknown result type (might be due to invalid IL or missing references)
		//IL_01a4: Unknown result type (might be due to invalid IL or missing references)
		//IL_0199: Unknown result type (might be due to invalid IL or missing references)
		//IL_019f: Unknown result type (might be due to invalid IL or missing references)
		//IL_01d7: Unknown result type (might be due to invalid IL or missing references)
		//IL_01d9: Unknown result type (might be due to invalid IL or missing references)
		//IL_01d0: Unknown result type (might be due to invalid IL or missing references)
		//IL_01c5: Unknown result type (might be due to invalid IL or missing references)
		//IL_01cb: Unknown result type (might be due to invalid IL or missing references)
		Nullable<ulong> val = timestamp;
		Timestamp = (val.HasValue ? val : (previous?.Timestamp ?? default(Nullable<ulong>)));
		Data = data ?? previous?.Data;
		DataRecordingFilter = (dataRecordingFilter ?? previous?.DataRecordingFilter) ?? Data;
		DataDetectorFilter = (dataDetectorFilter ?? previous?.DataDetectorFilter) ?? Data;
		Nullable<bool> val2 = rejected;
		Rejected = (val2.HasValue ? val2 : (previous?.Rejected ?? default(Nullable<bool>)));
		RecordStartPositions = recordStartPositions ?? previous?.RecordStartPositions;
		RecordStopPositions = recordStopPositions ?? previous?.RecordStopPositions;
		Nullable<int> val3 = level;
		Level = (val3.HasValue ? val3 : (previous?.Level ?? default(Nullable<int>)));
		SinglePeaks = singlePeaks ?? previous?.SinglePeaks;
		TimeBlocksPositivePeaks = timeBlocksPositivePeaks ?? previous?.TimeBlocksPositivePeaks;
		TimeBlocksNegativePeaks = timeBlocksNegativePeaks ?? previous?.TimeBlocksNegativePeaks;
		RecordStartIndexes = recordStartIndexes ?? previous?.RecordStartIndexes;
		RecordStopIndexes = recordStopIndexes ?? previous?.RecordStopIndexes;
		Nullable<double> val4 = emg;
		Emg = (val4.HasValue ? val4 : (previous?.Emg ?? default(Nullable<double>)));
		Nullable<PreAmplifierChannel> val5 = preAmplifierChannel;
		PreAmplifierChannel = (val5.HasValue ? val5 : (previous?.PreAmplifierChannel ?? default(Nullable<PreAmplifierChannel>)));
		RejectionReason = rejectionReason;
	}
}
