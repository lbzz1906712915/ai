using System;
using System.Data;
using System.Globalization;
using System.IO;
using System.Text;
using IA.Common.MIA;
using IA.MIA.IAB2loader;

namespace IA.MIA.Oae;

public class OaeLoader : Loader
{
	protected override void WriteEditSession()
	{
		if (base.im.CurrentSessionId == 0)
		{
			return;
		}
		byte[] array = new byte[0];
		ISession getSessionObject = base.im.GetSessionObject;
		getSessionObject.Id = base.im.CurrentSessionId;
		getSessionObject.Load();
		DataRowCollection rows = getSessionObject.GetTestList().Tables[0].Rows;
		foreach (DataRow item in rows)
		{
			array = ((Loader)this).AppendArray((byte[])item["fld_test_data"], array);
		}
		if (array.Length > 0)
		{
			FileStream fileStream = new FileStream(((Loader)this).ModulePath.FullName + "editERA.iad", FileMode.Create, FileAccess.Write, FileShare.None);
			BinaryWriter binaryWriter = new BinaryWriter(fileStream);
			binaryWriter.Write(array);
			fileStream.Close();
		}
	}

	protected override void SaveSessionsToXml()
	{
		DataSet sessionList = base.client.GetSessionList();
		if (sessionList == null)
		{
			return;
		}
		DataRowCollection rows = sessionList.Tables[0].Rows;
		if (rows == null)
		{
			return;
		}
		byte[] array = new byte[0];
		foreach (DataRow item in rows)
		{
			ISession getSessionObject = base.im.GetSessionObject;
			getSessionObject.Id = Convert.ToInt32(item["fld_id"], CultureInfo.InvariantCulture);
			getSessionObject.Load();
			if (Convert.ToString(item["fld_groupname"], CultureInfo.InvariantCulture) != ((Loader)this).ModuleName)
			{
				continue;
			}
			DataRowCollection rows2 = getSessionObject.GetTestList().Tables[0].Rows;
			foreach (DataRow item2 in rows2)
			{
				array = ((Loader)this).AppendArray((byte[])item2["fld_test_data"], array);
			}
		}
		if (array.Length > 0)
		{
			FileStream fileStream = new FileStream(((Loader)this).ModulePath.FullName + "hist.iad", FileMode.Create, FileAccess.Write, FileShare.None);
			BinaryWriter binaryWriter = new BinaryWriter(fileStream);
			binaryWriter.Write(array);
			fileStream.Close();
		}
	}

	protected override void StartModuleInterfaceWindow()
	{
		try
		{
			StringBuilder stringBuilder = new StringBuilder();
			FileStream fileStream = new FileStream(((Loader)this).ModulePath.FullName + "appname.iad", FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
			using (StreamReader streamReader = new StreamReader(fileStream, Encoding.UTF8))
			{
				string value = streamReader.ReadLine();
				stringBuilder.Append(value);
			}
			fileStream.Close();
		}
		catch
		{
			FileStream fileStream2 = new FileStream(((Loader)this).ModulePath.FullName + "appname.iad", FileMode.Create, FileAccess.Write, FileShare.None);
			using (StreamWriter streamWriter = new StreamWriter(fileStream2, Encoding.ASCII))
			{
				streamWriter.Write("IaBaseII");
			}
			fileStream2.Close();
		}
		((Loader)this).StartModuleInterfaceWindow();
	}

	protected override void ExitModule()
	{
		CheckForEditFile();
		((Loader)this).ExitModule();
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

	private void CheckForEditFile()
	{
		FileInfo fileInfo = new FileInfo(((Loader)this).ModulePath.FullName + ((Loader)this).EditFilename);
		if (!((Loader)this).ModuleEnabled || !fileInfo.Exists)
		{
			return;
		}
		FileStream fileStream = new FileStream(fileInfo.FullName, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
		BinaryReader binaryReader = new BinaryReader(fileStream);
		byte[] testData = binaryReader.ReadBytes((int)fileStream.Length);
		fileStream.Close();
		ISession getSessionObject = base.im.GetSessionObject;
		getSessionObject.Id = base.im.CurrentSessionId;
		getSessionObject.Load();
		if (getSessionObject.Id != 0)
		{
			ITest getTestObject = base.im.GetTestObject;
			DataSet testList = getSessionObject.GetTestList();
			foreach (DataRow row in testList.Tables[0].Rows)
			{
				getTestObject.Id = Convert.ToInt32(row["fld_id"], CultureInfo.InvariantCulture);
				getTestObject.Delete();
			}
			getTestObject = base.im.GetTestObject;
			getTestObject.SessionId = getSessionObject.Id;
			getTestObject.TestData = testData;
			getTestObject.SaveNew();
		}
		try
		{
			fileInfo.Delete();
		}
		catch
		{
		}
	}
}
