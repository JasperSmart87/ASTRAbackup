// Selected-process WASAPI capture. Protocol: ASCII header, then 48 kHz stereo PCM16.
// API reference: Microsoft's ApplicationLoopback sample (Windows build 20348+).
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

[ComImport, Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioClient {
    [PreserveSig] int Initialize(int mode, uint flags, long duration, long period, ref WaveFormat format, IntPtr session);
    [PreserveSig] int GetBufferSize(out uint frames);
    [PreserveSig] int GetStreamLatency(out long latency);
    [PreserveSig] int GetCurrentPadding(out uint padding);
    [PreserveSig] int IsFormatSupported(int mode, IntPtr format, out IntPtr closest);
    [PreserveSig] int GetMixFormat(out IntPtr format);
    [PreserveSig] int GetDevicePeriod(out long normal, out long minimum);
    [PreserveSig] int Start();
    [PreserveSig] int Stop();
    [PreserveSig] int Reset();
    [PreserveSig] int SetEventHandle(IntPtr handle);
    [PreserveSig] int GetService(ref Guid iid, [MarshalAs(UnmanagedType.IUnknown)] out object service);
}
[ComImport, Guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioCaptureClient {
    [PreserveSig] int GetBuffer(out IntPtr data, out uint frames, out uint flags, out ulong devicePosition, out ulong qpcPosition);
    [PreserveSig] int ReleaseBuffer(uint frames);
    [PreserveSig] int GetNextPacketSize(out uint frames);
}
[ComImport, Guid("72A22D78-CDE4-431D-B8CC-843A71199B6D"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IActivationOperation {
    [PreserveSig] int GetActivateResult(out int result, [MarshalAs(UnmanagedType.IUnknown)] out object client);
}
[ComVisible(true), Guid("41D949AB-9862-444A-80F6-C261334DA5EB"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IActivationCompletion {
    [PreserveSig] int ActivateCompleted(IActivationOperation operation);
}
[ComVisible(true), Guid("94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAgileObject {}
[ComVisible(true), ClassInterface(ClassInterfaceType.None)]
public class Completion : IActivationCompletion, IAgileObject {
    public readonly ManualResetEvent Ready = new ManualResetEvent(false);
    public object Client;
    public int Result;
    public int ActivateCompleted(IActivationOperation operation) {
        try {
            int activation;
            Result = operation.GetActivateResult(out activation, out Client);
            if (Result >= 0) Result = activation;
        } catch (Exception error) { Result = Marshal.GetHRForException(error); }
        finally { Ready.Set(); }
        return 0;
    }
}
[StructLayout(LayoutKind.Sequential, Pack=2)]
struct WaveFormat {
    public ushort Tag, Channels;
    public uint SamplesPerSecond, BytesPerSecond;
    public ushort BlockAlign, BitsPerSample, ExtraSize;
}
[StructLayout(LayoutKind.Explicit, Size=24)]
struct BlobVariant {
    [FieldOffset(0)] public ushort Type;
    [FieldOffset(8)] public uint Size;
    [FieldOffset(16)] public IntPtr Data;
}
class ProcessAudioCapture {
    [DllImport("Mmdevapi.dll", CharSet=CharSet.Unicode, ExactSpelling=true)]
    static extern int ActivateAudioInterfaceAsync(string path, ref Guid iid, ref BlobVariant parameters,
        IActivationCompletion completion, out IActivationOperation operation);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] static extern bool IsWindow(IntPtr hwnd);
    static volatile bool stopping;
    static void Check(int result) { if (result < 0) Marshal.ThrowExceptionForHR(result); }
    [MTAThread]
    static int Main(string[] args) {
        IAudioClient client = null;
        IAudioCaptureClient capture = null;
        IActivationOperation operation = null;
        IntPtr activation = IntPtr.Zero;
        Completion completion = new Completion();
        try {
            if (args.Length < 1 || args.Length > 2) throw new ArgumentException("Supply the selected window handle.");
            IntPtr hwnd = new IntPtr(long.Parse(args[0]));
            uint pid;
            if (!IsWindow(hwnd) || GetWindowThreadProcessId(hwnd, out pid) == 0 || pid == 0)
                throw new ArgumentException("Selected window is unavailable.");
            // AUDIOCLIENT_ACTIVATION_PARAMS: process loopback, target PID, include tree.
            activation = Marshal.AllocHGlobal(12);
            Marshal.WriteInt32(activation, 0, 1);
            uint capturePid = args.Length == 2 ? uint.Parse(args[1]) : pid;
            Marshal.WriteInt32(activation, 4, unchecked((int)capturePid));
            Marshal.WriteInt32(activation, 8, 0);
            BlobVariant parameters = new BlobVariant { Type=65, Size=12, Data=activation };
            Guid iid = typeof(IAudioClient).GUID;
            Check(ActivateAudioInterfaceAsync("VAD\\Process_Loopback", ref iid, ref parameters, completion, out operation));
            if (!completion.Ready.WaitOne(8000)) throw new TimeoutException("Process audio activation timed out.");
            Check(completion.Result);
            client = (IAudioClient)completion.Client;
            WaveFormat format = new WaveFormat { Tag=1, Channels=2, SamplesPerSecond=48000,
                BytesPerSecond=192000, BlockAlign=4, BitsPerSample=16 };
            Check(client.Initialize(0, 0x80060000, 0, 0, ref format, IntPtr.Zero));
            using (AutoResetEvent samplesReady = new AutoResetEvent(false)) {
                Check(client.SetEventHandle(samplesReady.SafeWaitHandle.DangerousGetHandle()));
                Guid captureId = typeof(IAudioCaptureClient).GUID;
                object service;
                Check(client.GetService(ref captureId, out service));
                capture = (IAudioCaptureClient)service;
                Check(client.Start());
                Stream output = Console.OpenStandardOutput();
                byte[] header = System.Text.Encoding.ASCII.GetBytes("ASTRA_PROCESS_AUDIO 48000 2 " + capturePid + "\n");
                output.Write(header, 0, header.Length); output.Flush();
                Thread stopReader = new Thread(delegate() { Console.In.ReadLine(); stopping=true; });
                stopReader.IsBackground=true; stopReader.Start();
                while (!stopping) {
                    uint owner;
                    if (!IsWindow(hwnd) || GetWindowThreadProcessId(hwnd, out owner) == 0 || owner != pid)
                        throw new IOException("Selected window closed or changed process.");
                    samplesReady.WaitOne(100);
                    uint available;
                    Check(capture.GetNextPacketSize(out available));
                    while (available > 0 && !stopping) {
                        IntPtr data; uint frames, flags; ulong devicePosition, qpcPosition;
                        Check(capture.GetBuffer(out data, out frames, out flags, out devicePosition, out qpcPosition));
                        try {
                            byte[] bytes = new byte[checked((int)frames * 4)];
                            if ((flags & 2) == 0) Marshal.Copy(data, bytes, 0, bytes.Length);
                            output.Write(bytes, 0, bytes.Length); output.Flush();
                        } finally { Check(capture.ReleaseBuffer(frames)); }
                        Check(capture.GetNextPacketSize(out available));
                    }
                }
            }
            return 0;
        } catch (Exception error) {
            Console.Error.WriteLine(error.GetType().Name + ": " + error.Message + " (0x" + error.HResult.ToString("X8") + ")");
            return 1;
        } finally {
            if (client != null) client.Stop();
            if (capture != null) Marshal.ReleaseComObject(capture);
            if (client != null) Marshal.ReleaseComObject(client);
            if (operation != null) Marshal.ReleaseComObject(operation);
            if (activation != IntPtr.Zero) Marshal.FreeHGlobal(activation);
            GC.KeepAlive(completion);
        }
    }
}
