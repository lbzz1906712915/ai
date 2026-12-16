using System;
using Demant.PlatformInternal.EpCore.Data;

namespace Demant.PlatformInternal.EpCore.Analyzers;

public class BufferSplitter : Object, IAnalyzer
{
	private bool isABuffer;

	private BufferPart bufferPartA;

	public AnalyzerData Process(AnalyzerData analyzerData)
	{
		isABuffer = !isABuffer;
		BufferPart bBuffer = new BufferPart(analyzerData.RawEegDatas);
		if (!isABuffer)
		{
			return analyzerData.SetABuffer(bufferPartA).SetBBuffer(bBuffer);
		}
		bufferPartA = bBuffer;
		return null;
	}

	public void Reset()
	{
		isABuffer = false;
		bufferPartA = null;
	}
}
