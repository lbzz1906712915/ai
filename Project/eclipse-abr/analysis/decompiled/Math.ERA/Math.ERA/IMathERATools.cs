using System.Runtime.InteropServices;

namespace Math.ERA;

[Guid("7E4FE954-2060-47C8-9095-A47B89763BFE")]
public interface IMathERATools
{
	void InverseFftComplex(ref double[] samplesReal, ref double[] samplesImaginary);

	void FftComplex(ref double[] samplesReal, ref double[] samplesImaginary);

	void Fft(ref double[] samples);

	double Correlation(double[] dataA, double[] dataB);

	void AddEpochAidedCorticalDetector(double[] ipsiA, double[] ipsiB, double[] contraA, double[] contraB);

	void InitializeAidedCorticalDetector(int epochLength, int numberOfEpochs, int epochsInBlock, int passCriteria, int pointOfInterestStart, int pointOfInterestEnd, int sampleRate);

	void LogFMPiIntermediateInformation(bool logFMPiIntermediateInformation);

	void SetLogFMPiIntermediateInformationFileName(string logFMPiIntermediateInformationFileName);

	string GetInformationAboutFMPiAlgorithm();

	bool AnyAidedCorticalDetectorData();

	bool AnyAidedCorticalDetectorDataIpsi();

	bool AnyAidedCorticalDetectorDataContra();

	void GetIpsiAidedCorticalDetector(ref double[] samplesIpsi, ref double[] samplesIpsiA, ref double[] samplesIpsiB, int size);

	void GetContraAidedCorticalDetector(ref double[] samplesContra, ref double[] samplesContraA, ref double[] samplesContraB, int size);

	void GetFMPiAidedCorticalDetector(ref double fmpi);

	void GetBackgroundNoiseAidedCorticalDetector(ref double backgroundNoise);

	void GetSweepCountsAidedCorticalDetector(ref double countTotal, ref double countAccepted, ref double countRejected);

	void GetQualityMeasureAidedCorticalDetector(ref double testValue, ref double fValue, ref double criticalFValue, ref bool hasPassed, ref double snr, ref double residualNoise, ref double pValue, ref double dofNumerator, ref double dofDenominator, ref int passCriteria, ref int maximumStatisticalTests);

	void SetQualityMeasure1MergeWaveforms(double testValue, double fValue, double criticalFValue, bool hasPassed, double snr, double residualNoise, double pValue, double dofNumerator, double dofDenominator, int passCriteria, int maximumStatisticalTests);

	void SetQualityMeasure2MergeWaveforms(double testValue, double fValue, double criticalFValue, bool hasPassed, double snr, double residualNoise, double pValue, double dofNumerator, double dofDenominator, int passCriteria, int maximumStatisticalTests);

	void SetAverageData1MergeWaveforms(double[] averageDataTotal, double[] averageDataA, double[] averageDataB);

	void SetAverageData2MergeWaveforms(double[] averageDataTotal, double[] averageDataA, double[] averageDataB);

	void GetAverageDataMergeWaveforms(ref double[] averageDataTotal, ref double[] averageDataA, ref double[] averageDataB, int size);

	void MergeTwoWaveforms(int pointOfInterestStart, int pointOfInterestEnd);

	void GetFMPiMergeTwoWaveforms(ref double fmpi);

	void GetBackgroundNoiseMergeTwoWaveforms(ref double backgroundNoise);

	void GetQualityMeasureMergeTwoWaveforms(ref double testValue, ref double fValue, ref double criticalFValue, ref bool hasPassed, ref double snr, ref double residualNoise, ref double pValue, ref double dofNumerator, ref double dofDenominator, ref int passCriteria, ref int maximumStatisticalTests);
}
