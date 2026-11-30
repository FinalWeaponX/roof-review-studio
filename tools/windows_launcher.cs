using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("Roof Review Studio")]
[assembly: System.Reflection.AssemblyProduct("Roof Review Studio")]
[assembly: System.Reflection.AssemblyDescription("Desktop editor for roof outlines and raster masks")]

internal static class StudioLauncher
{
    // Escape each argument according to the Windows command-line quoting rules.
    private static string Quote(string argument)
    {
        var encoded = new StringBuilder("\"");
        int backslashes = 0;
        foreach (char ch in argument)
        {
            if (ch == '\\')
            {
                backslashes++;
                continue;
            }
            if (ch == '"')
                encoded.Append('\\', backslashes * 2 + 1);
            else
                encoded.Append('\\', backslashes);
            encoded.Append(ch);
            backslashes = 0;
        }
        return encoded.Append('\\', backslashes * 2).Append('"').ToString();
    }

    [STAThread]
    private static int Main(string[] args)
    {
        string app = AppDomain.CurrentDomain.BaseDirectory;
        string runtime = Path.Combine(app, "runtime");
        var arguments = new StringBuilder("-B -X utf8 ");
        arguments.Append(Quote(Path.Combine(app, "roof_review.py")));
        foreach (string argument in args)
            arguments.Append(" ").Append(Quote(argument));
        var start = new ProcessStartInfo(Path.Combine(runtime, "pythonw.exe"), arguments.ToString());
        start.UseShellExecute = false;
        start.EnvironmentVariables["TCL_LIBRARY"] = Path.Combine(runtime, @"tcl\tcl8.6");
        start.EnvironmentVariables["TK_LIBRARY"] = Path.Combine(runtime, @"tcl\tk8.6");
        try
        {
            using (var child = Process.Start(start))
            {
                child.WaitForExit();
                return child.ExitCode;
            }
        }
        catch (Exception problem)
        {
            MessageBox.Show("Extract the entire application folder and launch RoofReviewStudio.exe again.\n\n"
                + problem.Message, "Roof Review Studio", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
