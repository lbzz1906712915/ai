using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using MathNet.Numerics.LinearAlgebra;
using MathNet.Numerics.LinearAlgebra.Double;

namespace Demant.PlatformInternal.EpCore.Algorithms.HotellingT2;

internal class HotellingT2Statistics : Object
{
	private Vector<double> averageVector;

	private readonly int extractedFeatures;

	private readonly HotellingT2Settings hotellingT2Settings;

	private Matrix<double> vMatrix;

	private Matrix<double> previouslyCovarianceMatrix;

	private Matrix<double> sigmaN1;

	private Matrix<double> outerProduct;

	private Vector<double> myN1;

	private int nEpochs;

	private double[] featureEpochs;

	private int runs;

	private CovarianceCalculationMethod covarianceCalculationMethod;

	public HotellingT2Statistics(HotellingT2Settings settings, CovarianceCalculationMethod covarianceCalculationMethod = CovarianceCalculationMethod.RecursiveApproximation)
	{
		hotellingT2Settings = settings;
		extractedFeatures = settings.NumberOfExtractedFeatures;
		averageVector = new DenseVector(extractedFeatures);
		myN1 = new DenseVector(extractedFeatures);
		previouslyCovarianceMatrix = new DenseMatrix(extractedFeatures, extractedFeatures);
		sigmaN1 = new DenseMatrix(extractedFeatures, extractedFeatures);
		vMatrix = new DenseMatrix(0, extractedFeatures);
		runs = 0;
		this.covarianceCalculationMethod = covarianceCalculationMethod;
	}

	public double CalculateHT2(List<double[]> epochs)
	{
		featureEpochs = (double[])(object)new Double[hotellingT2Settings.NumberOfExtractedFeatures * epochs.Count];
		int num = 0;
		IEnumerator<double[]> enumerator = Enumerable.Select<double[], double[]>((IEnumerable<double[]>)(object)epochs, (Func<double[], double[]>)GenerateAverageEpochArray).GetEnumerator();
		try
		{
			while (((IEnumerator)enumerator).MoveNext())
			{
				double[] current = enumerator.Current;
				foreach (double num2 in current)
				{
					featureEpochs[num++] = num2;
				}
			}
		}
		finally
		{
			if (enumerator != null)
			{
				((IDisposable)enumerator).Dispose();
			}
		}
		return CalculateStatistics(featureEpochs.Length / hotellingT2Settings.NumberOfExtractedFeatures, featureEpochs);
	}

	internal double CalculateStatistics(int rows, double[] features)
	{
		runs++;
		int num = extractedFeatures * hotellingT2Settings.NumberOfEpochForEachStatisticalTest;
		double[] array = (double[])(object)new Double[num];
		Array.Copy((Array)(object)features, features.Length - num, (Array)(object)array, 0, num);
		Matrix<double> matrix = new DenseMatrix(extractedFeatures, rows, features);
		matrix = matrix.Transpose();
		return covarianceCalculationMethod switch
		{
			CovarianceCalculationMethod.Full => CalculateFullCovarianceMatrix(matrix), 
			CovarianceCalculationMethod.RecursiveFull => CalculateRecursiveFullCovarianceMatrix(matrix), 
			CovarianceCalculationMethod.RecursiveApproximation => CalculateRecursiveApproximationCovarianceMatrix(matrix), 
			_ => 0.0, 
		};
	}

	private double CalculateRecursiveApproximationCovarianceMatrix(Matrix<double> input)
	{
		averageVector = ((runs - 1) * averageVector + input.ColumnSums() / input.RowCount) / runs;
		previouslyCovarianceMatrix = GetRecursiveCovarianceMatrix(input);
		Matrix<double> matrix = previouslyCovarianceMatrix.Inverse();
		return runs * input.RowCount * averageVector * matrix * averageVector;
	}

	private double CalculateRecursiveFullCovarianceMatrix(Matrix<double> input)
	{
		IEnumerator<Vector<double>> enumerator = input.EnumerateRows().GetEnumerator();
		try
		{
			while (((IEnumerator)enumerator).MoveNext())
			{
				Vector<double> current = enumerator.Current;
				nEpochs++;
				if (nEpochs == 1)
				{
					myN1 = current;
					sigmaN1 = new DenseMatrix(extractedFeatures, extractedFeatures);
					outerProduct = new DenseMatrix(extractedFeatures, extractedFeatures);
				}
				else
				{
					Vector<double> delta = current - myN1;
					double num = ((double)nEpochs - 2.0) / (double)(nEpochs - 1);
					GenerateOuterProduct(delta);
					sigmaN1 = num * sigmaN1 + outerProduct / nEpochs;
					myN1 = ((nEpochs - 1) * myN1 + current) / nEpochs;
				}
			}
		}
		finally
		{
			if (enumerator != null)
			{
				((IDisposable)enumerator).Dispose();
			}
		}
		Matrix<double> matrix = sigmaN1.Inverse();
		return nEpochs * myN1 * matrix * myN1;
	}

	private double CalculateFullCovarianceMatrix(Matrix<double> input)
	{
		IEnumerator<Vector<double>> enumerator = input.EnumerateRows().GetEnumerator();
		try
		{
			while (((IEnumerator)enumerator).MoveNext())
			{
				Vector<double> current = enumerator.Current;
				vMatrix = vMatrix.InsertRow(vMatrix.RowCount, current);
			}
		}
		finally
		{
			if (enumerator != null)
			{
				((IDisposable)enumerator).Dispose();
			}
		}
		Vector<double> vector = vMatrix.ColumnSums() / vMatrix.RowCount;
		Matrix<double> matrix = GetCovarianceMatrix(vMatrix, vector).Inverse();
		return vMatrix.RowCount * vector * matrix * vector;
	}

	private void GenerateOuterProduct(Vector<double> delta)
	{
		for (int i = 0; i < extractedFeatures; i++)
		{
			double num = delta[i];
			outerProduct[i, i] = num * num;
			for (int j = i + 1; j < extractedFeatures; j++)
			{
				Matrix<double> matrix = outerProduct;
				int row = i;
				int column = j;
				double value = (outerProduct[j, i] = num * delta[j]);
				matrix[row, column] = value;
			}
		}
	}

	private Matrix<double> GetCovarianceMatrix(Matrix<double> input, Vector<double> average)
	{
		DenseMatrix denseMatrix = DenseMatrix.OfColumnVectors(Enumerable.Zip<Vector<double>, double, Vector<double>>(input.EnumerateColumns(), (IEnumerable<double>)(object)average, (Func<Vector<double>, double, Vector<double>>)((Vector<double> col, double avg) => col - avg)));
		int num = ((input.RowCount == 1) ? 1 : (input.RowCount - 1));
		return denseMatrix.TransposeThisAndMultiply(denseMatrix) / num;
	}

	private Matrix<double> GetRecursiveCovarianceMatrix(Matrix<double> input)
	{
		Vector<double> average = input.ColumnSums() / input.RowCount;
		Matrix<double> covarianceMatrix = GetCovarianceMatrix(input, average);
		return ((runs - 1) * previouslyCovarianceMatrix + covarianceMatrix) / runs;
	}

	private double[] GenerateAverageEpochArray(IReadOnlyList<double> epoch)
	{
		double num = (double)hotellingT2Settings.NumberOfPointsToAnalyze / (double)extractedFeatures;
		int firstIndexToAnalyze = hotellingT2Settings.FirstIndexToAnalyze;
		double num2 = 1.0 / num;
		double[] array = (double[])(object)new Double[extractedFeatures];
		for (int i = firstIndexToAnalyze; i < extractedFeatures; i++)
		{
			int num3 = (int)((double)i * num);
			double num4 = 0.0;
			switch ((int)num)
			{
			case 1:
				num4 = epoch[num3];
				break;
			case 2:
				num4 = epoch[num3] + epoch[num3 + 1];
				break;
			case 3:
				num4 = epoch[num3] + epoch[num3 + 1] + epoch[num3 + 2];
				break;
			case 4:
				num4 = epoch[num3] + epoch[num3 + 1] + epoch[num3 + 2] + epoch[num3 + 3];
				break;
			default:
			{
				int num5 = num3 + (int)num;
				for (int j = num3; j < num5; j++)
				{
					num4 += epoch[j];
				}
				break;
			}
			}
			array[i] = num4 * num2;
		}
		return array;
	}
}
