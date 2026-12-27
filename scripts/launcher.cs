using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Threading;
using System.Windows.Forms;

namespace LeitorVirtualLauncher
{
    static class Program
    {
        private const string BaseUrl = "http://127.0.0.1:8000";
        private const string HealthUrl = BaseUrl + "/api/health";

        [STAThread]
        static void Main()
        {
            string appDir = AppDomain.CurrentDomain.BaseDirectory;

            // Se o servidor ja estiver rodando, apenas abre o navegador.
            if (IsServerUp())
            {
                OpenBrowser();
                return;
            }

            string pythonPath = Path.Combine(appDir, ".venv", "Scripts", "python.exe");
            if (!File.Exists(pythonPath))
            {
                pythonPath = Path.Combine(appDir, ".venv", "Scripts", "pythonw.exe");
            }

            if (!File.Exists(pythonPath))
            {
                MessageBox.Show(
                    "Ambiente virtual (.venv) nao encontrado nesta pasta.\n\n" +
                    "Verifique se o LeitorVirtual.exe esta na raiz do projeto:\n" + appDir,
                    "Leitor Virtual",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return;
            }

            string modelPath = Path.Combine(appDir, "models", "kokoro-v1.0.onnx");
            if (!File.Exists(modelPath))
            {
                DialogResult answer = MessageBox.Show(
                    "Os modelos de voz offline ainda nao foram encontrados em models\\.\n\n" +
                    "Deseja abrir o Leitor Virtual mesmo assim?",
                    "Leitor Virtual",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Warning
                );
                if (answer != DialogResult.Yes)
                {
                    return;
                }
            }

            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = pythonPath,
                    Arguments = "-m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-use-colors",
                    WorkingDirectory = appDir,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    WindowStyle = ProcessWindowStyle.Hidden
                };
                psi.EnvironmentVariables["LEITOR_AUTO_SHUTDOWN"] = "1";
                psi.EnvironmentVariables["LEITOR_SHUTDOWN_GRACE_SECONDS"] = "5";

                Process proc = Process.Start(psi);
                if (proc == null)
                {
                    MessageBox.Show(
                        "Nao foi possivel iniciar o servidor do Leitor Virtual.",
                        "Leitor Virtual",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                    return;
                }

                // Aguarda o servidor responder (ate 15 segundos).
                bool ready = false;
                for (int i = 0; i < 60; i++)
                {
                    if (proc.HasExited)
                    {
                        break;
                    }
                    if (IsServerUp())
                    {
                        ready = true;
                        break;
                    }
                    Thread.Sleep(250);
                }

                if (ready)
                {
                    OpenBrowser();
                }
                else if (proc.HasExited)
                {
                    MessageBox.Show(
                        "O servidor encerrou inesperadamente antes de abrir.\n" +
                        "Tente executar iniciar.bat para ver o detalhe do erro.",
                        "Leitor Virtual",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                }
                else
                {
                    // Ainda pode estar subindo; abre o navegador assim mesmo.
                    OpenBrowser();
                }
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "Erro ao iniciar o Leitor Virtual:\n" + ex.Message,
                    "Leitor Virtual",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
            }
        }

        private static bool IsServerUp()
        {
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(HealthUrl);
                req.Method = "GET";
                req.Timeout = 500;
                req.Proxy = null;
                using (var resp = (HttpWebResponse)req.GetResponse())
                {
                    return resp.StatusCode == HttpStatusCode.OK;
                }
            }
            catch
            {
                return false;
            }
        }

        private static void OpenBrowser()
        {
            Process.Start(new ProcessStartInfo
            {
                FileName = BaseUrl,
                UseShellExecute = true
            });
        }
    }
}
