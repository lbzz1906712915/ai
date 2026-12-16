using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.Text;
using IA.Common.MIA.Shell;
using IA.MIA.Assr.Properties;
using IA.MIA.IAB2loader;

namespace IA.MIA.Assr;

[ModuleType(Product = "ASSR", Manufacturer = "IA", FrameworkVersion = "2.0", Priority = 100, Version = "1.1.0.0")]
public class AssrModule : Loader
{
	public AssrModule()
	{
		string[] instrumentNames = new string[1] { "Eclipse" };
		((Loader)this).ModuleFolderName = "ASSR";
		((Loader)this).InstrumentNames = instrumentNames;
		MemoryStream memoryStream = new MemoryStream();
		((Image)Resources.assr).Save((Stream)memoryStream, ImageFormat.Png);
		((Loader)this).ModuleBitmap = memoryStream;
		Initialize();
	}

	private void Initialize()
	{
		((Loader)this).ModuleName = "ASSR";
	}

	protected override void SaveClientInfo()
	{
		StringBuilder stringBuilder = new StringBuilder();
		string text = ",";
		char paddingChar = Convert.ToChar("0", CultureInfo.InvariantCulture);
		stringBuilder.Append(((Loader)this).Encaps(base.client.FirstName) + text);
		stringBuilder.Append(((Loader)this).Encaps(base.client.LastName) + text);
		DateTime dateTime = ((Loader)this).ToDateTime(base.client.BirthDate);
		stringBuilder.AppendFormat("\"{0}{1}{2}\"" + text, new object[3]
		{
			dateTime.Year.ToString(CultureInfo.InvariantCulture).PadLeft(2, paddingChar),
			dateTime.Month.ToString(CultureInfo.InvariantCulture).PadLeft(2, paddingChar),
			dateTime.Day.ToString(CultureInfo.InvariantCulture).PadLeft(2, paddingChar)
		});
		stringBuilder.Append(((Loader)this).Encaps(base.client.PersonNumber.ToString(CultureInfo.InvariantCulture)) + text);
		stringBuilder.Append(((Loader)this).Encaps(base.client.Address + " " + base.client.Address2) + text);
		stringBuilder.Append(((Loader)this).Encaps(base.client.City) + text);
		stringBuilder.Append(((Loader)this).Encaps(base.client.State) + text);
		stringBuilder.Append(((Loader)this).Encaps(base.client.ZipCode) + text);
		string text2 = "";
		CultureInfo[] cultures = CultureInfo.GetCultures(CultureTypes.SpecificCultures);
		CultureInfo[] array = cultures;
		foreach (CultureInfo cultureInfo in array)
		{
			if (cultureInfo.LCID == base.client.CountryId)
			{
				text2 = cultureInfo.DisplayName;
				int num = text2.LastIndexOf("(");
				text2 = text2.Substring(num + 1, text2.Length - num - 2);
				stringBuilder.Append(((Loader)this).Encaps(text2) + ",");
				break;
			}
		}
		if (text2.Length == 0)
		{
			stringBuilder.Append(((Loader)this).Encaps(string.Empty) + text);
		}
		dateTime = ((Loader)this).ToDateTime(base.client.CreateDate);
		stringBuilder.AppendFormat("\"{0}-{1}-{2}\"" + text, new object[3]
		{
			dateTime.Year.ToString(CultureInfo.InvariantCulture).PadLeft(2, paddingChar),
			dateTime.Month.ToString(CultureInfo.InvariantCulture).PadLeft(2, paddingChar),
			dateTime.Day.ToString(CultureInfo.InvariantCulture).PadLeft(2, paddingChar)
		});
		stringBuilder.Append(((Loader)this).Encaps(base.examiner.Initials) + text);
		stringBuilder.Append(((Loader)this).Encaps(string.Empty) + text);
		stringBuilder.Append(((Loader)this).Encaps(string.Empty) + text);
		if (base.client.Male.HasValue)
		{
			stringBuilder.Append(((Loader)this).Encaps(base.client.Male.Value ? "M" : "F") + text);
		}
		else
		{
			stringBuilder.Append("\" \"" + text);
		}
		stringBuilder.Append(((Loader)this).Encaps(base.client.Telephone) + text);
		stringBuilder.Append(((Loader)this).Encaps(base.instrument.InstrumentName) + text);
		stringBuilder.Append(((Loader)this).Encaps(base.hardwareGroup.Id.ToString(CultureInfo.InvariantCulture)) + text);
		stringBuilder.Append(((Loader)this).Encaps(base.hardwareGroup.GroupName) + text);
		stringBuilder.Append(((Loader)this).Encaps(base.client.Email));
		FileStream fileStream = new FileStream(((Loader)this).ModulePath.FullName + "cpr.iad", FileMode.Create, FileAccess.Write, FileShare.None);
		using (StreamWriter streamWriter = new StreamWriter(fileStream, Encoding.Default))
		{
			streamWriter.WriteLine((object?)stringBuilder);
		}
		fileStream.Close();
	}

	protected override void SaveClinicInfo()
	{
		StringBuilder stringBuilder = new StringBuilder();
		char paddingChar = Convert.ToChar("0", CultureInfo.InvariantCulture);
		stringBuilder.Append(((Loader)this).Encaps(base.clinic.Id.ToString(CultureInfo.InvariantCulture)) + ",");
		stringBuilder.Append(((Loader)this).Encaps(base.clinic.UniqueId) + ",");
		stringBuilder.Append(((Loader)this).Encaps(base.clinic.Name) + ",");
		stringBuilder.Append(((Loader)this).Encaps(base.clinic.Address + " " + base.clinic.Address2) + ",");
		stringBuilder.Append(((Loader)this).Encaps(base.clinic.City) + ",");
		stringBuilder.Append(((Loader)this).Encaps(base.clinic.State) + ",");
		stringBuilder.Append(((Loader)this).Encaps(base.clinic.ZipCode) + ",");
		string text = "";
		CultureInfo[] cultures = CultureInfo.GetCultures(CultureTypes.SpecificCultures);
		CultureInfo[] array = cultures;
		foreach (CultureInfo cultureInfo in array)
		{
			if (cultureInfo.LCID == base.clinic.CountryId)
			{
				text = cultureInfo.DisplayName;
				int num = text.LastIndexOf("(");
				text = text.Substring(num + 1, text.Length - num - 2);
				stringBuilder.Append(((Loader)this).Encaps(text) + ",");
				break;
			}
		}
		if (text.Length == 0)
		{
			stringBuilder.Append(((Loader)this).Encaps(string.Empty) + ",");
		}
		stringBuilder.Append(((Loader)this).Encaps(base.clinic.Telephone) + ",");
		stringBuilder.Append(((Loader)this).Encaps(base.clinic.FaxNumber) + ",");
		DateTime dateTime = ((Loader)this).ToDateTime(base.clinic.CreateDate);
		stringBuilder.AppendFormat("\"{0}{1}{2}\",", new object[3]
		{
			dateTime.Year.ToString(CultureInfo.InvariantCulture).PadLeft(2, paddingChar),
			dateTime.Month.ToString(CultureInfo.InvariantCulture).PadLeft(2, paddingChar),
			dateTime.Day.ToString(CultureInfo.InvariantCulture).PadLeft(2, paddingChar)
		});
		stringBuilder.Append(((Loader)this).Encaps(base.clinic.Email));
		FileStream fileStream = new FileStream(((Loader)this).ModulePath.FullName + "company.iad", FileMode.Create, FileAccess.Write, FileShare.None);
		using (StreamWriter streamWriter = new StreamWriter(fileStream, Encoding.Default))
		{
			streamWriter.WriteLine((object?)stringBuilder);
		}
		fileStream.Close();
	}
}
