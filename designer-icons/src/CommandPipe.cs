// Lets another program drive the running helper, for example the Ignition Designer Tools launcher,
// which runs it with --no-tray and puts its menu items in its own tray menu:
//
//   DesignerIcons.exe --command <name>     sends one command; exit code 0 when the helper accepted it
//
// Commands: ping, status, edit, reapply, standins-on, standins-off, standins-toggle, open-folder,
// show-tray, hide-tray, exit.

using System;
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Text;
using System.Threading;

namespace DesignerIcons
{
    static class CommandPipe
    {
        // One per Windows session, like the single-instance mutex.
        static string Name { get { return "DesignerIcons.Commands." + Process.GetCurrentProcess().SessionId; } }

        /// <summary>Sends a command to the running helper; returns its reply, or null if none is listening.</summary>
        public static string Send(string command, int timeoutMs)
        {
            try
            {
                using (var pipe = new NamedPipeClientStream(".", Name, PipeDirection.InOut))
                {
                    pipe.Connect(timeoutMs);
                    var writer = new StreamWriter(pipe, new UTF8Encoding(false));
                    writer.AutoFlush = true;
                    var reader = new StreamReader(pipe, Encoding.UTF8);
                    writer.WriteLine(command);
                    return reader.ReadLine();
                }
            }
            catch (Exception)
            {
                return null;
            }
        }

        /// <summary>Answers commands on a background thread; the handler returns the reply line.</summary>
        public static void Serve(Func<string, string> handler, Action<string> log)
        {
            var thread = new Thread(delegate ()
            {
                while (true)
                {
                    try
                    {
                        using (var pipe = new NamedPipeServerStream(Name, PipeDirection.InOut, 1))
                        {
                            pipe.WaitForConnection();
                            var reader = new StreamReader(pipe, Encoding.UTF8);
                            var writer = new StreamWriter(pipe, new UTF8Encoding(false));
                            writer.AutoFlush = true;
                            string command = (reader.ReadLine() ?? "").Trim();
                            string reply;
                            try { reply = handler(command); }
                            catch (Exception ex) { reply = "error: " + ex.Message; }
                            writer.WriteLine(reply ?? "ok");
                            try { pipe.WaitForPipeDrain(); } catch { }
                        }
                    }
                    catch (Exception ex)
                    {
                        log("command pipe: " + ex.Message);
                        Thread.Sleep(1000);
                    }
                }
            });
            thread.IsBackground = true;
            thread.Name = "command-pipe";
            thread.Start();
        }
    }
}
