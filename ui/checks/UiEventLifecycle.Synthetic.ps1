# Edited by: OpenAI-Codex_Responsible: Source_Code
# Edited by: OpenAI-Codex_setup_response
# Edited by: OpenAI-Codex_traffic_display
# Edited by: OpenAI-Codex_desktop_review
# Edited by: OpenAI-Codex_ownership_review
# Edited by: OpenAI-Codex_Source_Code
# Edited by: OpenAI-Codex
# In-memory checks extract production methods and replace only external dependencies with fakes.
$ErrorActionPreference = 'Stop'
$lf = [string][char]10
$crlf = [string][char]13 + [char]10
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$protocol = [IO.File]::ReadAllText((Join-Path $root 'UiStatusProtocol.cs')).Replace($crlf, $lf)
$client = [IO.File]::ReadAllText((Join-Path $root 'UiPipeClient.cs')).Replace($crlf, $lf)
$window = [IO.File]::ReadAllText((Join-Path $root 'MainWindow.xaml.cs')).Replace($crlf, $lf)

function Slice([string]$source, [string]$start, [string]$end) {
    $i = $source.IndexOf($start, [StringComparison]::Ordinal)
    if ($i -lt 0 -or $source.IndexOf($start, $i + $start.Length, [StringComparison]::Ordinal) -ge 0) {
        throw "Production start marker is missing or repeated: $start"
    }
    $j = $source.IndexOf($end, [StringComparison]::Ordinal)
    if ($j -lt ($i + $start.Length) -or $source.IndexOf($end, $j + $end.Length, [StringComparison]::Ordinal) -ge 0) {
        throw "Production end marker is missing, repeated, or out of order: $end"
    }
    return $source.Substring($i, $j - $i)
}
function One([string]$source, [string]$old, [string]$new) {
    if (($source.Length - $source.Replace($old, '').Length) / $old.Length -ne 1) {
        throw "Production replacement marker is missing or repeated: $old"
    }
    return $source.Replace($old, $new)
}

$actualEvents = Slice $client 'internal enum PipeEventKind' 'internal sealed class UiPipeClient'
$setup = [IO.File]::ReadAllText((Join-Path $root 'GameControlSetupShortcut.cs'))
$movement = [IO.File]::ReadAllText((Join-Path $root 'GameControlMovementProgress.cs'))
$setupTypes = (Slice $movement 'internal readonly record struct GameControlMovementSession' '// Only game-reported values') +
    (Slice $setup 'internal enum GameControlSetupPhase' 'public partial class MainWindow')
$actualClientCore = Slice $client '    private long _serviceEpoch' '    internal UiPipeClient(string trustedPythonImage)'
$actualGate = Slice $window '    private bool InvalidateServiceEpoch' '    private void StartServiceConnection'
$actualGate = One $actualGate 'private void OnEvent(UiPipeClient sender' 'internal void OnEvent(UiPipeClientExtract sender'
$run = Slice $client '    internal async Task RunAsync(CancellationToken cancellation)' '    private bool VerifyServer'
$run = One $run 'await Task.Delay(1000, cancellation)' 'await FakeDelay(cancellation)'
$copy = Slice $window '    private string BuildStatusSnapshot()' '    private bool InvalidateServiceEpoch'
$apply = Slice $window '    private void ApplyStatus(UiStatus? status)' '    private void NavigationExpiryTimer_Tick'
$navtimer = Slice $window '    private void NavigationExpiryTimer_Tick' '    private void StatusExpiryTimer_Tick'
$fresh = Slice $window '    private bool IsStatusFresh(UiStatus status)' '    private void ApplyExpiredStatus()'
$expired = Slice $window '    private void ApplyExpiredStatus()' '    private void RefreshNavigationTime()'
$refresh = Slice $window '    private void RefreshNavigationTime()' '    private static string DescribeNativeControlStatus'
$timer = Slice $window '    private void StatusExpiryTimer_Tick' '    private bool IsStatusFresh'
$perception = Slice $window '    private void ApplyPerception(PerceptionStatus? status)' '    private void RecordStatus(UiStatus? status, bool telemetryFresh)'
$record = Slice $window '    private void RecordStatus(UiStatus? status, bool telemetryFresh)' '    private void AddActivity(string message)'
$connect = Slice $window '    private void StartServiceConnection()' '    private void StartPythonService()'
$connect = One $connect 'UiPipeClient client = new(' 'UiPipeClientExtract client = new('
$connect = One $connect 'client.RunAsync(' 'client.RunTracked('
$start = Slice $window '    private void StartPythonService()' '    private void RestartPythonService()'
$start = One $start 'Process? process = null;' 'FakeProcess? process = null;'
$start = One $start 'process = new Process' 'process = new FakeProcess'
$restart = Slice $window '    private void RestartPythonService()' '    private string? TrustedControlServerImage()'
$exit = Slice $window '    private void HandlePythonServiceExit(Process process)' '    private void StopPythonService()'
$exit = One $exit 'HandlePythonServiceExit(Process process)' 'HandlePythonServiceExit(FakeProcess process)'
$stop = Slice $window '    private void StopPythonService()' '    private void RequestDisengage('
$stop = One $stop 'Process? process = _pythonServiceProcess;' 'FakeProcess? process = _pythonServiceProcess;'
$closing = Slice $window '    private void Window_Closed' '    private void Window_SourceInitialized'
$processExited = Slice $window '    private void PythonServiceProcess_Exited' '    private void HandlePythonServiceExit'
$processExited = One $processExited 'sender is not Process process' 'sender is not FakeProcess process'

$head=@'
internal enum PipeDirection { InOut }
internal enum PipeOptions { Asynchronous }
__EVENT_TYPES__
internal sealed class Session
{
internal readonly Queue<Task<byte[]>> Frames=new();
internal Session(params Task<byte[]>[] frames){foreach(var frame in frames)Frames.Enqueue(frame);}
}
internal static class FakeTransport
{
internal static readonly Queue<Session> Sessions=new();
internal static CancellationTokenSource Cancel=new();
internal static bool ConstructorThrows=false,StartFalse=false,StartThrows=false;
internal static Action? OnStart=null;
internal static Action? OnSetText=null;
internal static FakeProcess? LastProcess=null;
internal static int ReadersStarted,Constructed,ProcessStarts,DelayCalls;
internal static readonly List<Task> Tasks=new();
}
internal sealed class NamedPipeClientStream: IDisposable
{
internal readonly Session Session;
internal NamedPipeClientStream(string host,string name,PipeDirection direction,PipeOptions options)
{
if(FakeTransport.Sessions.Count==0){FakeTransport.Cancel.Cancel();throw new OperationCanceledException();}
Session=FakeTransport.Sessions.Dequeue();
}
internal Task ConnectAsync(int timeout,CancellationToken cancellation)=>Task.CompletedTask;
public void Dispose(){}
}
internal sealed class UiPipeClientExtract
{
private const string PipeName="fake";
internal UiPipeClientExtract(){if(FakeTransport.ConstructorThrows)throw new IOException("fake constructor");FakeTransport.Constructed++;}
internal UiPipeClientExtract(string path):this(){}
internal Task RunTracked(CancellationToken cancellation)
{FakeTransport.ReadersStarted++;Task task=RunAsync(cancellation);lock(FakeTransport.Tasks)FakeTransport.Tasks.Add(task);return task;}
__CLIENT_CORE__
private static bool VerifyServer(NamedPipeClientStream p)=>true;
private static string QpcNanoseconds()=>"1200000000";
private static ulong QpcNanosecondsValue()=>UiPipeClient.QpcNanosecondsValue();
internal readonly TaskCompletionSource<string> DisengageSent=new(TaskCreationOptions.RunContinuationsAsynchronously);
internal readonly TaskCompletionSource<(string Id,long Revision)> EngageSent=new(TaskCreationOptions.RunContinuationsAsynchronously);
private Task SendAsync(NamedPipeClientStream p,object m,CancellationToken c)
{
 var frame=JsonSerializer.SerializeToElement(m);
 if(frame.GetProperty("type").GetString()=="disengage")
    DisengageSent.TrySetResult(frame.GetProperty("id").GetString()!);
 if(frame.GetProperty("type").GetString()=="engage")
    EngageSent.TrySetResult((frame.GetProperty("id").GetString()!,frame.GetProperty("payload").GetProperty("state_revision").GetInt64()));
 return Task.CompletedTask;
}
private static Task FakeDelay(CancellationToken c){FakeTransport.DelayCalls++;return Task.CompletedTask;}
private static Task<byte[]> ReadAsync(NamedPipeClientStream p,CancellationToken c)
{
if(p.Session.Frames.Count==0)throw new IOException("end fake connection");
return p.Session.Frames.Dequeue();
}
'@
$middle=@'
}
internal sealed class FakeProcess:IDisposable
{
internal bool HasExited{get;set;}
internal object? StartInfo{get;set;}
internal bool EnableRaisingEvents{get;set;}
internal bool Start(){FakeTransport.LastProcess=this;FakeTransport.ProcessStarts++;if(FakeTransport.StartThrows)throw new IOException("fake start");if(FakeTransport.StartFalse)return false;FakeTransport.OnStart?.Invoke();return true;}
internal int Kills,Disposals;internal Action? OnKill=null;
internal event EventHandler? Exited;
internal void Kill(bool entireProcessTree){Kills++;OnKill?.Invoke();}
internal bool WaitForExit(int ms)=>true;
public void Dispose(){Disposals++;}
internal void RaiseExited()=>Exited?.Invoke(this,EventArgs.Empty);
}
internal sealed class RestartPolicy{internal int Attempts;internal bool Allow=true;internal bool TryConsumeRestart(){Attempts++;return Allow;}}
internal sealed class FakeDispatcher
{
internal bool HasShutdownStarted{get;set;}
internal bool ThrowOnBegin{get;set;}
internal readonly ConcurrentQueue<Action> Actions=new();
internal object BeginInvoke(Action action){if(ThrowOnBegin)throw new InvalidOperationException("fake dispatcher");Actions.Enqueue(action);return action;}
internal void Pump(){while(Actions.TryDequeue(out var action))action();}
}
internal static class PythonServiceLauncher
{
internal static bool IsAvailable(string root,string ui)=>true;
internal static string RuntimePath(string root)=>"fake";
internal static object CreateStartInfo(string root,string ui,string? game)=>new();
}
internal sealed class TextStub { string text=""; internal string Text { get=>text; set { FakeTransport.OnSetText?.Invoke(); text=value; } } }
internal static class UiPipeClient
{
internal static ulong Clock=1_200_000_000UL;
internal static bool ClockThrows=false;
internal static int ClockCalls=0, ThrowOnClockCall=0;
internal static readonly Queue<ulong> ClockSequence=new();
internal static ulong QpcNanosecondsValue()
{
ClockCalls++;
if(ClockThrows || (ThrowOnClockCall > 0 && ClockCalls == ThrowOnClockCall))
    throw new InvalidOperationException("fake clock");
return ClockSequence.Count > 0 ? ClockSequence.Dequeue() : Clock;
}
}
internal static class Strings
{
internal static string NavigationTimeFormat="{0:0}:{1:00}:{2:00}",DistanceKmFormat="{0:N1} km";
internal static string ProtocolUnverifiedReportFormat="Service reported state: {0}; issue: {1}. Protocol version unverified.",
ActivityServiceConnected="connected",ActivityServiceDisconnected="disconnected",
ActivityTelemetryAvailable="telemetry available",ActivityTelemetryUnavailable="telemetry unavailable",
ActivityStateChangedFormat="Service state changed to {0}.",ActivityIssueFormat="Service reported: {0}";
internal static string Unavailable="unavailable",Connection="connection",Status="status",
AutomationState="automation",TelemetryAge="age",NotProvided="unknown",Speed="speed",Kmh="kmh",
SpeedLimit="limit",DistanceRemaining="distance",PerceptionFreshnessUnknown="unknown perception",
FrameCaptureLabel="frame",GameFocusLabel="focus",InputMonitoringLabel="input",ManualInputLabel="manual",
LaneConfidenceLabel="lane",FrontObstacleLabel="front",TelemetryAgeFormat="{0:0.000}",OfflineState="offline",
NotConnected="not connected",NotConnectedDetail="not connected",Pending="pending",Available="available",
ServiceConnected="service connected",ErrorStaleStatus="stale status";
internal static string StatusActive="active",StatusInactive="inactive",LaneConfidenceFormat="{0:F1}%",
StatusClear="clear",StatusNotClear="not clear",StatusNotValidated="unvalidated",
GameTrafficVehicle="possible vehicle (game traffic)",GameAndImageObstacle="game traffic and image obstruction";
internal static string DriverAssistSignalBlocked="assist blocked",SignalCautionLabel="signal",SignalCautionImage="image red light",
SignalCautionGame="game red light",SignalCautionBoth="both report red";
}
internal sealed class FakeTimer
{
internal event EventHandler? Tick { add{} remove{} }
internal void Stop(){}
}
internal sealed class FakeCapture:IDisposable { internal int CancelCalls; internal void CancelDriverAssist(){CancelCalls++;} public void Dispose(){} }
internal static class SystemParameters { internal static event EventHandler? StaticPropertyChanged { add{} remove{} } }
internal static class SystemEvents { internal static event EventHandler? UserPreferenceChanged { add{} remove{} } }
internal sealed class MainWindowExtract
{
readonly FakeTimer _navigationExpiryTimer=new();
// Edited by: OpenAI-Codex_Responsible: Source_Code
readonly ButtonStub DisengageButton=new(),EngageButton=new();
readonly TextStub DriverAssistStatus=new();
private sealed class ButtonStub { internal bool IsEnabled { get; set; } }
FakeCapture? _perceptionCapture;
void NavigationExpiryTimer_Tick(object? sender,EventArgs e)=>RefreshNavigationTime();
void SystemParameters_StaticPropertyChanged(object? sender,EventArgs e){}
void SystemEvents_UserPreferenceChanged(object? sender,EventArgs e){}
internal void Close()=>Window_Closed(null,EventArgs.Empty);

readonly NavigationTimeDisplay _navigationTime=new();
readonly GameControlSetupPrompt _setupPrompt;
internal Action? _refreshVisibleGameSetup;
internal GameControlSetupPrompt SetupPrompt=>_setupPrompt;
internal UiStatus? RawLatest=>_latestStatus;
internal long UiSequence=>_uiSequence;
UiPipeClientExtract? _service;
UiStatus? _latestStatus;
bool _statusExpired,_hasObservedServiceConnection,_serviceConnected,_restartInProgress;
bool _isClosing=false,_generationClosed,_tokenFault,_serviceLaunchReady,_startInProgress;
bool? _lastTelemetryFresh;string? _lastLoggedState,_lastLoggedErrorCode;
long _uiEpoch=1,_uiGeneration,_uiSequence;
string? _pythonInstallRoot="fake",_uiExecutable="fake";
FakeProcess? _pythonServiceProcess;
readonly RestartPolicy _serviceRestartPolicy=new();
readonly TextStub EtaValue=new(), ConnectionTitle=new(), ConnectionDetail=new(), AutomationStateValue=new(),
SpeedValue=new(), SpeedLimitValue=new(), DistanceValue=new(), FrameCaptureValue=new(), GameFocusValue=new(),
InputMonitoringValue=new(), ManualInputValue=new(), LaneConfidenceValue=new(), FrontObstacleValue=new(),
SignalCautionValue=new(),
GameCheck=new(),ConnectorCheck=new(),ControlCheck=new();
internal readonly List<string> Activity=new();
internal MainWindowExtract(UiPipeClientExtract? service, Func<nint>? foreground = null)
{
    _service = service;
    _setupPrompt = new GameControlSetupPrompt(foreground);
}
internal UiPipeClientExtract? Service=>_service;
readonly int _startsAtConstruction=FakeTransport.ProcessStarts;
internal int Starts=>FakeTransport.ProcessStarts-_startsAtConstruction;
internal void PrepareForEventProbe(){if(_service is null)throw new InvalidOperationException();_uiEpoch=_service.CurrentEpoch;_serviceLaunchReady=true;}
internal bool Ready=>_serviceLaunchReady;
internal int RestartAttempts=>_serviceRestartPolicy.Attempts;
internal void DisableRestart()=>_serviceRestartPolicy.Allow=false;
internal void StartDirect()=>StartPythonService();
internal readonly FakeDispatcher Dispatcher=new();
readonly CancellationTokenSource _serviceCancellation=FakeTransport.Cancel;
private string? TrustedControlServerImage()=>null;
internal void Connect()=>StartServiceConnection();
internal void Pump()=>Dispatcher.Pump();
internal long UiEpoch=>_uiEpoch;internal FakeProcess? Process=>_pythonServiceProcess;
internal bool ClockFaulted=>_navigationTime.ClockFaulted;
internal string Speed=>SpeedValue.Text;internal string Limit=>SpeedLimitValue.Text;internal string Distance=>DistanceValue.Text;internal string Eta=>EtaValue.Text;
internal string Automation=>AutomationStateValue.Text;internal string Detail=>ConnectionDetail.Text;
internal string Frame=>FrameCaptureValue.Text;internal string Control=>ControlCheck.Text;
internal string Front=>FrontObstacleValue.Text;
internal string Signal=>SignalCautionValue.Text;
internal FakeCapture PrimeAssistForProbe(){EngageButton.IsEnabled=true;return _perceptionCapture=new FakeCapture();}
internal bool AssistBlocked=>!EngageButton.IsEnabled && DriverAssistStatus.Text==Strings.DriverAssistSignalBlocked;
internal string Game=>GameCheck.Text;internal string Connector=>ConnectorCheck.Text;
internal void SetEpochForProbe(long value)=>_uiEpoch=value;
internal void SetProcess(FakeProcess p)=>_pythonServiceProcess=p;
private static string StateDescription(string s)=>s;
private static string ErrorDescription(string s)=>s;
private static string DescribeNativeControlStatus(NativeControlStatus? s)=>s?.State??"unknown";
private static string FormatKmh(double? v)=>v is double n?(n*3.6).ToString("N0",CultureInfo.CurrentCulture):"--";
private void UpdateConnectionDetail(string s){ConnectionDetail.Text=s;}
__APPLY_PERCEPTION__
private void AddActivity(string message)=>Activity.Add(message);
private void AnnounceActivityUpdate(){}

internal void ExitCallback(FakeProcess p)=>PythonServiceProcess_Exited(p,EventArgs.Empty);
__UI_GATE__
internal void Restart()=>RestartPythonService();
internal void Stop()=>StopPythonService();
internal void Exit(FakeProcess p)=>HandlePythonServiceExit(p);
internal string Copy()=>BuildStatusSnapshot();
internal void StatusTick()=>StatusExpiryTimer_Tick(null,EventArgs.Empty);
internal void NavigationTick()=>NavigationExpiryTimer_Tick(null,EventArgs.Empty);
internal bool ProbeWithinAge(UiStatus s,ulong now)=>IsWithinLocalSourceAge(s,now);
'@

$head=$head.Replace('__EVENT_TYPES__',$actualEvents).Replace('__CLIENT_CORE__',$actualClientCore+@'
internal void SetCountersForProbe(long epoch,long generation,long sequence)
{_serviceEpoch=epoch;_connectionGeneration=generation;_sequence=sequence;}
internal long EngageInvalidationForProbe=>_engageInvalidation;
internal Task? EngageSlotForProbe=>Volatile.Read(ref _engageSignal)?.Task;
'@)
$middle=$middle.Replace('__UI_GATE__',$actualGate).Replace('__APPLY_PERCEPTION__',$perception)
$middle=One $middle 'void NavigationExpiryTimer_Tick(object? sender,EventArgs e)=>RefreshNavigationTime();' $navtimer.Trim()
$tail=@'
public static class Probe
{
static int n;
static void C(bool b,string name){n++;if(!b)throw new Exception($"case {n}: {name}");}
static byte[] Bytes(string s)=>System.Text.Encoding.UTF8.GetBytes(s);
static Task<byte[]> Now(string s)=>Task.FromResult(Bytes(s));
static string Ack(string version)=>JsonSerializer.Serialize(new
{type="hello_ack",version,id="u-1",timestamp="1000000000",payload=new{selected_version=version}});
static string Status(string version,bool badOptional=false)
{
var telemetry=new Dictionary<string,object?> {["speed_mps"]=10.0,["speed_limit_mps"]=20.0,
["navigation_distance_m"]=1250.0,["telemetry_age_s"]=0.1,
["telemetry_snapshot_timestamp_ns"]="1000000000",["navigation_time_s"]=300.0,
["navigation_time_sample_timestamp_ns"]="1000000000"};
var payload=new Dictionary<string,object?> {["state"]="engaged",["error_code"]="CONTROL_UNAVAILABLE",
["state_revision"]=0,["telemetry"]=telemetry,
["perception"]=new{frame_valid=true,frame_age_s=.01,game_focused=true,input_monitor_healthy=true,
manual_input_active=false,lane_confidence=.9,front_clear=true},
["control"]=new{connection="connected",state="engaged",reason="none"}};
if(version is "1.0" or "1.1" or "1.2")
{
telemetry.Remove("telemetry_snapshot_timestamp_ns");
telemetry.Remove("navigation_time_s");
telemetry.Remove("navigation_time_sample_timestamp_ns");
}
if(version=="1.0"){payload.Remove("perception");payload.Remove("control");}
if(version=="1.1")payload.Remove("control");
string json=JsonSerializer.Serialize(new{type="status",version,id="p-3",timestamp="1100000000",payload});
return badOptional?json.Replace("\"frame_valid\":true","\"frame_valid\":\"bad\""):json;
}
static void Wait(Func<bool> predicate,string message)
{if(!SpinWait.SpinUntil(predicate,TimeSpan.FromSeconds(3)))throw new Exception("timeout: "+message);}
static void Pump(MainWindowExtract w,UiPipeClientExtract c,ConcurrentQueue<PipeEvent> q,List<PipeEvent> seen)
{while(q.TryDequeue(out var e)){seen.Add(e);w.OnEvent(c,e);}}
static bool CompletedSuccessfully(Task task)
{
try{return task.Wait(TimeSpan.FromSeconds(3))&&task.IsCompletedSuccessfully;}
catch(AggregateException){return false;}
}
internal static void CheckTrafficWarning()
{
    var report=UiStatusProtocol.ParseStatus(Bytes(Status("1.3")),"1.3");
    const ulong envelope=1_100_000_000, telemetry=1_050_000_000, frame=1_100_000_000;
    var hazard=report with { TelemetrySnapshotTimestampNs=telemetry, NavigationTimeSampleTimestampNs=telemetry,
        AgeS=.05, Perception=report.Perception! with { GameTrafficCaution=true, FrontClear=null,
            ObservationTimestampNs=frame, FrameAgeS=0 } };
    foreach (bool copyFirst in new[]{false,true})
    {
        var client=new UiPipeClientExtract();
        var window=new MainWindowExtract(client);
        window.PrepareForEventProbe();
        UiPipeClient.Clock=envelope;
        long sequence=0;
        void Deliver(UiStatus value)=>window.OnEvent(client,new PipeEvent(1,1,++sequence,PipeEventKind.Status,value));
        Deliver(hazard);
        C(window.Front==Strings.GameTrafficVehicle && window.Copy().Contains("front: "+Strings.GameTrafficVehicle),
            "traffic alone is identified in the panel and copied status at the 50 ms pairing limit");
        Deliver(hazard with { Perception=hazard.Perception! with { FrontClear=false } });
        C(window.Front==Strings.GameAndImageObstacle,"game traffic and a camera obstruction are identified together");
        Deliver(hazard with { Perception=hazard.Perception! with { FrontClear=true } });
        C(window.Front==Strings.GameTrafficVehicle,"a conflicting clear report cannot erase a traffic warning");
        Deliver(report);
        C(window.Front==Strings.StatusClear,"a later image-only report clears the previous traffic source label");
        foreach (var invalid in new[] {
            hazard with { TelemetrySnapshotTimestampNs=telemetry-1, NavigationTimeSampleTimestampNs=telemetry-1 },
            hazard with { TelemetrySnapshotTimestampNs=null },
            hazard with { AgeS=.250000001 },
            hazard with { Perception=hazard.Perception! with { ObservationTimestampNs=null } },
            hazard with { Perception=hazard.Perception! with { GameFocused=false } },
            hazard with { ErrorCode="TELEMETRY_STALE" },
            hazard with { NegotiatedVersion="1.2" }
        })
        {
            Deliver(invalid);
            C(window.Front==Strings.NotProvided,"a mismatched or unverified warning is unavailable");
        }
        Deliver(hazard);
        UiPipeClient.Clock=frame+150_000_000;
        window.NavigationTick();
        C(window.Front==Strings.GameTrafficVehicle,"a 150 ms frame can still support the warning");
        UiPipeClient.Clock++;
        if (copyFirst)
            C(window.Copy().Contains("front: "+Strings.NotProvided),"Copy expires the warning before a timer tick");
        else
            window.NavigationTick();
        C(window.Front==Strings.NotProvided,"the display no longer presents an expired traffic warning");
    }
    var combined=hazard with { AgeS=.2, Perception=hazard.Perception! with { FrontClear=false,SignalCaution="both" } };
    foreach (bool copyFirst in new[]{false,true})
    {
        UiPipeClient.Clock=envelope;
        var client=new UiPipeClientExtract();
        var window=new MainWindowExtract(client);
        window.PrepareForEventProbe();
        long sequence=0;
        void Deliver(UiStatus value)=>window.OnEvent(client,new PipeEvent(1,1,++sequence,PipeEventKind.Status,value));
        foreach (var invalid in new[] {
            combined with { Perception=combined.Perception! with { GameFocused=false } },
            combined with { Perception=combined.Perception! with { FrameValid=false } },
            combined with { Perception=combined.Perception! with { ObservationTimestampNs=null } },
            combined with { MessageVersion="1.2",NegotiatedVersion="1.2" },
            combined with { ErrorCode="GAME_NOT_RUNNING" }
        })
        {
            Deliver(invalid);
            C(window.Front==Strings.NotProvided && window.Signal==Strings.NotProvided,
                "a dual-source report needs a verified focused frame to retain either camera warning");
        }
        var capture=window.PrimeAssistForProbe();
        long priorInvalidation=client.EngageInvalidationForProbe;
        Deliver(combined);
        C(capture.CancelCalls==1 && client.EngageInvalidationForProbe>priorInvalidation && window.AssistBlocked,
            "dual-source warnings withdraw pending assist");
        void At(ulong elapsed,string front,string signal)
        {
            UiPipeClient.Clock=envelope+elapsed;
            if (!copyFirst)
            {
                window.NavigationTick();
                C(window.Front==front && window.Signal==signal,"timer must refresh both road fields at "+elapsed);
            }
            string copy=window.Copy();
            C(copy.Contains("front: "+front) && copy.Contains("signal: "+signal) &&
                window.Front==front && window.Signal==signal && window.AssistBlocked,
                "copied status and panel must agree on surviving evidence at "+elapsed+" copyFirst="+copyFirst);
        }
        // The reported snapshot age starts at 200 ms. The focused camera observation starts at zero.
        At(50_000_000,Strings.GameAndImageObstacle,Strings.SignalCautionBoth);
        At(50_000_001,Strings.StatusNotClear,Strings.SignalCautionImage);
        At(150_000_000,Strings.StatusNotClear,Strings.SignalCautionImage);
        At(150_000_001,Strings.NotProvided,Strings.NotProvided);
    }
}
internal static void CheckSignalWarning()
{
    const ulong frame=1_100_000_000, telemetry=frame-50_000_000;
    string json=Status("1.3").Replace("\"1000000000\"", JsonSerializer.Serialize(telemetry.ToString()))
        .Replace("\"telemetry_age_s\":0.1", "\"telemetry_age_s\":0.05")
        .Replace("\"frame_valid\":true", "\"observation_timestamp_ns\":\"1100000000\",\"frame_valid\":true");
    foreach (var (source, expected) in new[] { ("image",Strings.SignalCautionImage),
        ("game",Strings.SignalCautionGame), ("both",Strings.SignalCautionBoth) })
    {
        var client=new UiPipeClientExtract();
        var window=new MainWindowExtract(client);
        UiPipeClient.Clock=frame;
        window.PrepareForEventProbe();
        long sequence=0;
        void Deliver(UiStatus value)=>window.OnEvent(client,new PipeEvent(1,1,++sequence,PipeEventKind.Status,value));
        string wire=json.Replace("\"front_clear\":true", "\"front_clear\":true,\"signal_caution\":"+JsonSerializer.Serialize(source));
        var warning=UiStatusProtocol.ParseStatus(Bytes(wire),"1.3");
        var perception=warning.Perception!;
        var capture=window.PrimeAssistForProbe();
        long priorInvalidation=client.EngageInvalidationForProbe;
        Deliver(warning);
        C(window.Signal==expected && window.Front!=Strings.StatusClear && window.Copy().Contains("signal: "+expected),
            "the negotiated signal source is visible and copied without asserting clearance: "+source);
        C(capture.CancelCalls==1 && client.EngageInvalidationForProbe>priorInvalidation && window.AssistBlocked &&
            window.Automation==Strings.Unavailable,"a delivered warning withdraws pending assist and hides an engaged claim");
        Deliver(warning with {State="ready",ErrorCode=null});
        C(window.Automation==Strings.Unavailable && window.Detail==Strings.Unavailable &&
            window.Copy().Contains("automation: "+Strings.Unavailable),"a ready claim cannot override a signal warning");
        Deliver(warning with { Perception=perception with { GameTrafficCaution=true,FrontClear=false } });
        C(window.Front==Strings.GameAndImageObstacle && window.Signal==expected,
            "the obstacle field and the signal field keep independent evidence");
        foreach (var unpaired in new[] {
            warning with { TelemetrySnapshotTimestampNs=telemetry-1,NavigationTimeSampleTimestampNs=telemetry-1 },
            warning with { TelemetrySnapshotTimestampNs=null },
            warning with { ErrorCode="TELEMETRY_STALE" },
            warning with { ErrorCode="TELEMETRY_UNAVAILABLE" },
            warning with { AgeS=.250000001 }
        })
        {
            Deliver(unpaired);
            string surviving=source=="game"?Strings.NotProvided:Strings.SignalCautionImage;
            C(window.Signal==surviving && window.Copy().Contains("signal: "+surviving),
                "only the camera component survives loss of paired telemetry: "+source);
        }
        foreach (var invalid in new[] {
            warning with { Perception=perception with { FrameValid=false } },
            warning with { Perception=perception with { GameFocused=false } },
            warning with { Perception=perception with { ObservationTimestampNs=null } },
            warning with { Perception=perception with { FrameAgeS=.150000001 } },
            warning with { ErrorCode="GAME_NOT_RUNNING" },
            warning with { NegotiatedVersion="1.2" },
            UiStatusProtocol.ParseStatus(Bytes(json),"1.3")
        })
        {
            Deliver(warning);
            Deliver(invalid);
            C(window.Signal==Strings.NotProvided && window.Copy().Contains("signal: "+Strings.NotProvided),
                "an omitted, untrusted or stale signal clears the previous warning: "+source);
        }
        Deliver(warning with { Perception=perception with { FrameAgeS=0 } });
        UiPipeClient.Clock=frame+150_000_000;
        window.NavigationTick();
        C(window.Signal==expected,"the last fresh frame is still present: "+source);
        UiPipeClient.Clock++;
        if (source=="image") window.NavigationTick();
        else C(window.Copy().Contains("signal: "+Strings.NotProvided),"copy checks freshness before the timer: "+source);
        C(window.Signal==Strings.NotProvided,"the clock expiry clears the displayed signal: "+source);
    }
}
internal static void CheckSignalCommandVeto()
{
    var cancel=new CancellationTokenSource();
    var finalRead=new TaskCompletionSource<byte[]>(TaskCreationOptions.RunContinuationsAsynchronously);
    var warning=Status("1.3").Replace("\"front_clear\":true","\"front_clear\":true,\"signal_caution\":\"image\"");
    var client=new UiPipeClientExtract();
    bool queued=false;
    Task? slot=null;
    int reports=0;
    // Keep the warning away from the window to exercise the gap before Dispatcher delivery.
    client.StatusChanged+=item=>{
        if(item.Kind!=PipeEventKind.Status)return;
        reports++;
        if(reports==1)
        {
            slot=client.EngageSlotForProbe;
            queued=client.RequestEngage(item.Epoch,item.Generation,8,UiPipeClient.Clock,UiPipeClient.Clock+1_000_000);
        }
    };
    FakeTransport.Sessions.Enqueue(new Session(Now(Ack("1.3")),Now(Status("1.3")),Now(warning),
        Now(Status("1.2")),finalRead.Task));
    Task worker=client.RunAsync(cancel.Token);
    try
    {
        C(reports==3 && queued && client.EngageInvalidationForProbe>0 &&
            !ReferenceEquals(slot,client.EngageSlotForProbe) && !client.EngageSent.Task.IsCompleted,
            "a parsed signal invalidates a queued request before UI delivery even after an unverified report");
        slot=client.EngageSlotForProbe;
        C(client.RequestEngage(client.CurrentEpoch,1,9,UiPipeClient.Clock,UiPipeClient.Clock+1_000_000),
            "a delayed UI action can reach the live pipe while the warning is displayed");
        Wait(()=>!ReferenceEquals(slot,client.EngageSlotForProbe),"pipe processes a delayed request");
    }
    finally
    {
        cancel.Cancel();
        finalRead.TrySetCanceled(cancel.Token);
        try { if(!worker.Wait(TimeSpan.FromSeconds(3)))throw new Exception("signal probe did not retire"); }
        finally { cancel.Dispose(); }
    }
    C(!client.EngageSent.Task.IsCompleted,"the warning also suppresses an engage queued after its receipt");
}
public static string Run(string focusCasesJson)
{
CultureInfo.CurrentCulture=CultureInfo.InvariantCulture;
UiPipeClient.Clock=1_200_000_000UL;UiPipeClient.ClockThrows=false;
CheckTrafficWarning();
CheckSignalWarning();
CheckSignalCommandVeto();
var report=UiStatusProtocol.ParseStatus(Bytes(Status("1.3")),"1.3");
{
    var client=new UiPipeClientExtract();
    nint foreground=42;
    var window=new MainWindowExtract(client, () => foreground);
    UiPipeClient.Clock=1_150_000_000UL;
    window.PrepareForEventProbe();
    var session=new GameControlMovementSession(1,1,42,100);
    UiStatus StatusAt(long sequence)=>report with {
        EventIdentity=new UiStatusEventIdentity(1,1,sequence), Control=new NativeControlStatus("connected","disengaged",null)
    };
    window.OnEvent(client,new PipeEvent(1,1,1,PipeEventKind.Status,StatusAt(1)));
    var prompt=window.SetupPrompt;
    var delivered=new List<(long sequence,bool completeAxes)>();
    window._refreshVisibleGameSetup=()=>{
        var latest=window.RawLatest;
        delivered.Add((latest?.EventIdentity?.Sequence ?? 0,
            latest?.ControlInputs is { Steering: not null, Throttle: not null, Brake: not null }));
    };
    prompt.ObserveGame(100);
    C(prompt.TryStart(100,1,100) && prompt.Advance(2,session,null)==GameControlSetupTransition.Connected,
        "setup registers on a current connection before axes arrive");
    window.OnEvent(client,new PipeEvent(1,1,2,PipeEventKind.Status,StatusAt(2) with { ControlInputs=new(0,null,0) }));
    C(prompt.Phase==GameControlSetupPhase.Succeeded,"fresh connected status without axes retains setup");
    window.OnEvent(client,new PipeEvent(1,1,3,PipeEventKind.Status,StatusAt(3) with { Control=new("disconnected",null,null) }));
    window.OnEvent(client,new PipeEvent(1,1,4,PipeEventKind.Status,StatusAt(4) with { ControlInputs=new(0,0,0) }));
    C(delivered.Contains((2,false)) && delivered.Last()==(4,true),
        "the visible panel receives the incomplete sample and the later full sample between timer ticks");
    C(prompt.Phase==GameControlSetupPhase.Ready && !prompt.TryDismiss(GameControlSetupDismissal.Done,()=>true),"status delivery revokes setup even between panel ticks");
    C(prompt.TryStart(100,3,200,42) && prompt.Advance(4,session,201)==GameControlSetupTransition.Connected,
        "setup retry can re-register");
    window.OnEvent(client,new PipeEvent(1,1,5,PipeEventKind.Status,StatusAt(5) with {
        Perception=null, ControlInputs=new(0,0,0) }));
    C(prompt.Phase==GameControlSetupPhase.Succeeded,"missing focus observation preserves registration");
    using var fixture = JsonDocument.Parse(focusCasesJson);
    var cases = fixture.RootElement.GetProperty("cases");
    long sequence = 5;
    UiStatus Deliver(string name)
    {
        var status = UiStatusProtocol.ParseStatus(Bytes(cases.GetProperty(name).GetRawText()), "1.3") with {
            EventIdentity = new UiStatusEventIdentity(1, 1, ++sequence) };
        C(status.ControlResponse is { ObservedNs: 1_090_000_000UL, Axes: { Steering: 0, Throttle: 0, Brake: 0 } } &&
            UiStatusFreshness.TryGetControlResponseExpiry(status, UiPipeClient.Clock, out _),
            name + " carries the paired applied controls from the service independently of capture focus");
        window.OnEvent(client, new PipeEvent(1, 1, sequence, PipeEventKind.Status, status));
        return status;
    }
    foreach (string name in new[] { "missing", "expired", "no_image", "no_focus" })
    {
        var status = Deliver(name);
        C(prompt.Phase == GameControlSetupPhase.Succeeded &&
            !UiStatusFreshness.HasFreshFocusedFrame(status, UiPipeClient.Clock),
            name + " cannot complete a movement check or revoke registration while ETS2 is in front");
    }
    var focused = Deliver("focused");
    C(UiStatusFreshness.HasFreshFocusedFrame(focused, UiPipeClient.Clock) &&
        !UiStatusFreshness.HasFreshFocusedFrame(focused, UiPipeClient.Clock + 1),
        "a captured frame from the service expires just after 150 ms");
    C(!UiStatusFreshness.HasFreshFocusedFrame(focused with { Perception =
        focused.Perception! with { FrameAgeS = 0.15 } }, UiPipeClient.Clock),
        "a reported age at the limit cannot survive time spent in transit");
    foreground = 99;
    Deliver("no_focus");
    foreground = 42;
    Deliver("focused");
    C(prompt.Phase==GameControlSetupPhase.Ready,"delivered focus loss followed by recovery still requires a retry");
    C(prompt.TryStart(100,5,300) && prompt.Advance(6,session,301)==GameControlSetupTransition.Connected,
        "new attempt after reported focus loss can register");
    ++sequence;
    window.OnEvent(client,new PipeEvent(1,1,sequence,PipeEventKind.Status,StatusAt(sequence) with { TimestampNs=1 }));
    C(prompt.Phase==GameControlSetupPhase.Ready,"expired status revokes setup");
}
UiPipeClient.Clock=1_200_000_000UL;
var mismatch=UiStatusProtocol.ParseStatus(Bytes(Status("1.3")),"1.2");
var c=new UiPipeClientExtract();var w=new MainWindowExtract(c);w.PrepareForEventProbe();
w.OnEvent(c,new PipeEvent(1,1,1,PipeEventKind.Status,report));
C(w.Speed=="36"&&w.Automation=="engaged","matching status displays");
var nestedClient=new UiPipeClientExtract();var nestedWindow=new MainWindowExtract(nestedClient);
nestedWindow.PrepareForEventProbe();UiStatus nestedReport=report with{SpeedMps=20};bool nestedFired=false;
try
{
 FakeTransport.OnSetText=()=>{
  FakeTransport.OnSetText=null;nestedFired=true;
  nestedWindow.OnEvent(nestedClient,new PipeEvent(1,1,2,PipeEventKind.Status,nestedReport));
 };
 nestedWindow.OnEvent(nestedClient,new PipeEvent(1,1,1,PipeEventKind.Status,report));
 C(nestedFired&&nestedWindow.UiSequence==2&&ReferenceEquals(nestedWindow.RawLatest,nestedReport),
   "a reentrant newer event cannot be replaced when the generation clear returns");
 nestedWindow.OnEvent(nestedClient,new PipeEvent(1,1,2,PipeEventKind.Status,report));
 C(nestedWindow.UiSequence==2&&ReferenceEquals(nestedWindow.RawLatest,nestedReport),
   "the newer sequence is not accepted twice after the generation clear");
}
finally{FakeTransport.OnSetText=null;}
int beforeMismatch=w.Activity.Count;
w.OnEvent(c,new PipeEvent(1,1,2,PipeEventKind.Status,mismatch));
string engagedCopy=w.Copy();
C(w.Speed=="--"&&w.Automation=="unknown"&&w.Control=="unknown"&&engagedCopy.Contains("age: unknown")&&
  engagedCopy.Contains("automation: unknown")&&engagedCopy.Contains("Service reported state: engaged")&&
  engagedCopy.Contains("Protocol version unverified."),"mismatched engaged report is labeled and withheld in Copy");
C(!w.Activity.Skip(beforeMismatch).Any(x=>x.Contains("engaged")||x.Contains("CONTROL_UNAVAILABLE")),
  "mismatch does not log raw state or issue");
int beforeReady=w.Activity.Count;
w.OnEvent(c,new PipeEvent(1,1,3,PipeEventKind.Status,mismatch with{State="ready"}));
string readyCopy=w.Copy();
C(w.Automation=="unknown"&&w.Control=="unknown"&&readyCopy.Contains("automation: unknown")&&
  readyCopy.Contains("Service reported state: ready")&&readyCopy.Contains("Protocol version unverified."),
  "mismatched ready report is labeled and withheld in Copy");
C(!w.Activity.Skip(beforeReady).Any(x=>x.Contains("ready")),"mismatched ready is not logged as a verified state");
w.OnEvent(c,new PipeEvent(1,2,4,PipeEventKind.Starting,null));
w.OnEvent(c,new PipeEvent(1,2,5,PipeEventKind.Status,report));
w.OnEvent(c,new PipeEvent(1,1,6,PipeEventKind.Status,report with{SpeedMps=20}));
C(w.Speed=="36","older generation status rejected");
w.OnEvent(c,new PipeEvent(1,1,7,PipeEventKind.Disconnected,null));
C(w.Speed=="36","older generation disconnect rejected");
w.OnEvent(c,new PipeEvent(1,2,8,PipeEventKind.Disconnected,null));
w.OnEvent(c,new PipeEvent(1,2,9,PipeEventKind.Status,report));
C(w.Speed=="--"&&w.Automation=="offline","closed generation cannot revive");
w.OnEvent(c,new PipeEvent(1,3,10,PipeEventKind.Status,report));
C(w.Speed=="36","new generation can recover");
var process=new FakeProcess();w.SetProcess(process);FakeTransport.StartFalse=true;
try
{
 w.Restart();
 C(process.Kills==1&&process.Disposals==1&&!w.Ready&&w.Speed=="--","restart invalidates and attempts fake stop");
 w.OnEvent(c,new PipeEvent(1,3,11,PipeEventKind.Status,report));
 C(w.Speed=="--","restart rejects old epoch status");
}
finally{FakeTransport.StartFalse=false;FakeTransport.Cancel.Cancel();FakeTransport.Cancel.Dispose();}

UiPipeClient.Clock=1_200_000_000UL;FakeTransport.Cancel=new CancellationTokenSource();
var exitClient=new UiPipeClientExtract();var exitWindow=new MainWindowExtract(exitClient);
exitWindow.PrepareForEventProbe();exitWindow.DisableRestart();var exiting=new FakeProcess();exitWindow.SetProcess(exiting);
exitWindow.OnEvent(exitClient,new PipeEvent(1,1,1,PipeEventKind.Status,report));
FakeTransport.StartFalse=true;
try
{
 exitWindow.ExitCallback(exiting);
 C(exitWindow.Dispatcher.Actions.Count==1&&exitWindow.UiEpoch==1&&exitWindow.Speed=="36",
   "queued process exit has not yet revoked the UI epoch");
 exitWindow.Pump();
 C(exitWindow.UiEpoch>1&&!exitWindow.Ready&&exitWindow.Speed=="--"&&exiting.Disposals==1,
   "handled process exit revokes the UI epoch");
 exitWindow.OnEvent(exitClient,new PipeEvent(1,1,2,PipeEventKind.Status,report));
 C(exitWindow.Speed=="--","handled process exit rejects old status");
}
finally{FakeTransport.StartFalse=false;FakeTransport.Cancel.Cancel();FakeTransport.Cancel.Dispose();}

UiPipeClient.Clock=1_200_000_000UL;FakeTransport.Cancel=new CancellationTokenSource();
var closeClient=new UiPipeClientExtract();var closeWindow=new MainWindowExtract(closeClient);
closeWindow.PrepareForEventProbe();
closeWindow.OnEvent(closeClient,new PipeEvent(1,1,1,PipeEventKind.Starting,null));
_ = closeWindow.Dispatcher.BeginInvoke(new Action(()=>
    closeWindow.OnEvent(closeClient,new PipeEvent(1,1,2,PipeEventKind.Status,report))));
closeWindow.Close();closeWindow.Pump();
C(closeWindow.Speed=="--"&&closeWindow.Automation=="offline","closed window ignores queued old status");

UiPipeClient.Clock=1_200_000_000UL;FakeTransport.Cancel=new CancellationTokenSource();
FakeTransport.Sessions.Clear();
var heldMismatch=new TaskCompletionSource<byte[]>(TaskCreationOptions.RunContinuationsAsynchronously);
FakeTransport.Sessions.Enqueue(new Session(Now(Ack("1.2")),Now(Status("1.3")),heldMismatch.Task));
var negotiatedClient=new UiPipeClientExtract();var negotiatedWindow=new MainWindowExtract(negotiatedClient);
negotiatedWindow.PrepareForEventProbe();
bool negotiatedBound=false;
negotiatedClient.StatusChanged+=item=>{
 if(item.Kind==PipeEventKind.Status&&item.Status?.EventIdentity is UiStatusEventIdentity origin)
  negotiatedBound=origin.Epoch==item.Epoch&&origin.Generation==item.Generation&&origin.Sequence==item.Sequence;
 negotiatedWindow.OnEvent(negotiatedClient,item);
};
Task negotiatedWorker=negotiatedClient.RunAsync(FakeTransport.Cancel.Token);
try
{
 C(!negotiatedWorker.IsCompleted&&negotiatedWindow.Speed=="--"&&negotiatedWindow.Automation=="unknown",
   "RunAsync applies negotiated-version mismatch policy");
 C(negotiatedBound,"published status carries its original event identity");
 string negotiatedCopy=negotiatedWindow.Copy();
 negotiatedClient.RequestDisengage(negotiatedClient.CurrentEpoch,1);
 C(negotiatedClient.DisengageSent.Task.Wait(TimeSpan.FromSeconds(3))&&
   negotiatedClient.DisengageSent.Task.Result=="u-2"&&!heldMismatch.Task.IsCompleted,
   "disengage sent on the negotiated connection while the status read is pending");
 C(negotiatedWindow.Control=="unknown"&&negotiatedCopy.Contains("age: unknown")&&
   negotiatedCopy.Contains("automation: unknown")&&negotiatedCopy.Contains("Service reported state: engaged")&&
   negotiatedCopy.Contains("Protocol version unverified."),
   "mismatched control and copied report remain labeled and unknown");
}
finally
{
 FakeTransport.Cancel.Cancel();heldMismatch.TrySetException(new OperationCanceledException());
 try{if(!negotiatedWorker.Wait(TimeSpan.FromSeconds(3)))throw new Exception("negotiation worker did not retire");}
 finally{FakeTransport.Cancel.Dispose();}
}

UiPipeClient.Clock=1_200_000_000UL;FakeTransport.Cancel=new CancellationTokenSource();FakeTransport.Sessions.Clear();
var heldResponse=new TaskCompletionSource<byte[]>(TaskCreationOptions.RunContinuationsAsynchronously);
var heldAfterResponse=new TaskCompletionSource<byte[]>(TaskCreationOptions.RunContinuationsAsynchronously);
FakeTransport.Sessions.Enqueue(new Session(Now(Ack("1.3")),Now(Status("1.3")),heldResponse.Task,heldAfterResponse.Task));
var requestClient=new UiPipeClientExtract();
var firstStatus=new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
var responseStatus=new TaskCompletionSource<UiStatus>(TaskCreationOptions.RunContinuationsAsynchronously);
int requestStatusCount=0;
requestClient.StatusChanged+=item=>
{
 if(item.Kind==PipeEventKind.Status&&item.Status is UiStatus value)
 {
  if(Interlocked.Increment(ref requestStatusCount)==1)firstStatus.TrySetResult(true);
  else responseStatus.TrySetResult(value);
 }
};
Task requestWorker=requestClient.RunAsync(FakeTransport.Cancel.Token);
try
{
 C(firstStatus.Task.Wait(TimeSpan.FromSeconds(3)),"engage probe receives initial status");
 C(requestClient.RequestEngage(requestClient.CurrentEpoch,1,7,1_200_000_000UL,1_300_000_000UL),
   "engage request is queued for the live generation");
 C(requestClient.EngageSent.Task.Wait(TimeSpan.FromSeconds(3))&&
   requestClient.EngageSent.Task.Result==("u-2",7L),"engage sends the requested revision");
 heldResponse.TrySetResult(Bytes(Status("1.3").Replace("\"id\":\"p-3\"","\"id\":\"u-2\"")));
 C(responseStatus.Task.Wait(TimeSpan.FromSeconds(3))&&responseStatus.Task.Result.HasAgreedVersion,
   "a matched u- status response reaches the display path");
}
finally
{
 FakeTransport.Cancel.Cancel();heldResponse.TrySetException(new OperationCanceledException());
 heldAfterResponse.TrySetException(new OperationCanceledException());
 try{if(!requestWorker.Wait(TimeSpan.FromSeconds(3)))throw new Exception("engage worker did not retire");}
 finally{FakeTransport.Cancel.Dispose();}
}

UiPipeClient.Clock=1_200_000_000UL;FakeTransport.Cancel=new CancellationTokenSource();FakeTransport.Sessions.Clear();
FakeTransport.Sessions.Enqueue(new Session(Now(Ack("1.3")),
 Now(Status("1.3").Replace("\"id\":\"p-3\"","\"id\":\"u-99\""))));
var unmatchedClient=new UiPipeClientExtract();
var unmatchedDisconnect=new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
int unmatchedStatuses=0;
unmatchedClient.StatusChanged+=item=>
{
 if(item.Kind==PipeEventKind.Status)Interlocked.Increment(ref unmatchedStatuses);
 if(item.Kind==PipeEventKind.Disconnected)unmatchedDisconnect.TrySetResult(true);
};
Task unmatchedWorker=unmatchedClient.RunAsync(FakeTransport.Cancel.Token);
try
{
 C(unmatchedDisconnect.Task.Wait(TimeSpan.FromSeconds(3))&&unmatchedStatuses==0,
   "an unmatched u- status disconnects without being published");
}
finally
{
 FakeTransport.Cancel.Cancel();
 try{if(!unmatchedWorker.Wait(TimeSpan.FromSeconds(3)))throw new Exception("unmatched-response worker did not retire");}
 finally{FakeTransport.Cancel.Dispose();}
}

UiPipeClient.Clock=1_200_000_000UL;
FakeTransport.Cancel=new CancellationTokenSource();FakeTransport.Sessions.Clear();FakeTransport.Tasks.Clear();
FakeTransport.ReadersStarted=0;FakeTransport.StartFalse=true;
var held=new TaskCompletionSource<byte[]>(TaskCreationOptions.RunContinuationsAsynchronously);
FakeTransport.Sessions.Enqueue(new Session(held.Task));
var startup=new MainWindowExtract(null);
try
{
 startup.Connect();startup.Pump();
 C(startup.Service is not null&&!startup.Ready&&startup.Speed=="--"&&FakeTransport.ReadersStarted==1,"failed start does not admit status");
 startup.OnEvent(startup.Service!,new PipeEvent(startup.UiEpoch,1,1,PipeEventKind.Status,report));
 C(startup.Speed=="--","failed start ignores current-epoch status");
 startup.Connect();C(FakeTransport.ReadersStarted==1,"failed start does not duplicate reader");
}
finally
{
 FakeTransport.StartFalse=false;FakeTransport.Cancel.Cancel();held.TrySetException(new OperationCanceledException());
 try{foreach(Task task in FakeTransport.Tasks)if(!task.Wait(TimeSpan.FromSeconds(3)))throw new Exception("startup worker did not retire");}
 finally{FakeTransport.Cancel.Dispose();}
}

foreach(PipeEventKind kind in new[]{PipeEventKind.Starting,PipeEventKind.Status,PipeEventKind.Disconnected,PipeEventKind.TokenFault})
{
 UiPipeClient.Clock=1_200_000_000UL;FakeTransport.Cancel=new CancellationTokenSource();
 FakeTransport.Sessions.Clear();FakeTransport.DelayCalls=0;
 if(kind is PipeEventKind.Status or PipeEventKind.Disconnected)
     FakeTransport.Sessions.Enqueue(new Session(Now(Ack("1.3")),Now(Status("1.3"))));
 var client=new UiPipeClientExtract();var window=new MainWindowExtract(client);window.PrepareForEventProbe();
 var queuedWindow=new MainWindowExtract(client);queuedWindow.PrepareForEventProbe();
 queuedWindow.OnEvent(client,new PipeEvent(1,1,1,PipeEventKind.Status,report));
 if(kind is PipeEventKind.Starting or PipeEventKind.TokenFault)
     window.OnEvent(client,new PipeEvent(1,1,1,PipeEventKind.Status,report));
 if(kind==PipeEventKind.TokenFault)client.SetCountersForProbe(1,long.MaxValue,0);
 int calls=0;
 client.StatusChanged+=item=>
 {
  if(item.Kind==kind)
  {
   if(kind==PipeEventKind.Status)window.OnEvent(client,item);
   calls++;throw new InvalidOperationException("fake notification");
  }
  window.OnEvent(client,item);
 };
 Task task=client.RunAsync(FakeTransport.Cancel.Token);
 try
 {
  C(CompletedSuccessfully(task)&&calls==1&&client.IsTokenFaulted&&
    client.LastNotificationFailure=="InvalidOperationException"&&FakeTransport.DelayCalls==0,"notification faults once and exits: "+kind);
  C(kind==PipeEventKind.Disconnected ? client.LastFailure=="IOException" : client.LastFailure is null,"receive error is retained independently: "+kind);
  queuedWindow.OnEvent(client,new PipeEvent(1,2,2,PipeEventKind.Status,report with{SpeedMps=20}));
  C(queuedWindow.Speed=="--"&&queuedWindow.Automation=="offline","queued status is rejected after sender fault: "+kind);
  window.NavigationTick();window.StatusTick();
  C(window.Speed=="--"&&window.Automation=="offline","timer clears faulted status: "+kind);
 }
 finally
 {
  FakeTransport.Cancel.Cancel();
  try{if(!task.Wait(TimeSpan.FromSeconds(3)))throw new Exception("notification worker did not retire");}
  catch(AggregateException){}
  finally{FakeTransport.Cancel.Dispose();}
 }
}

{
 string goodHello=Ack("1.3");
 string missingTime=goodHello.Replace("\"timestamp\":\"1000000000\",","");
 string invalidTime=goodHello.Replace("\"timestamp\":\"1000000000\"","\"timestamp\":\"01\"");
 C(missingTime!=goodHello&&invalidTime!=goodHello,"invalid hello fixtures changed");
 var cases=new[]{
  (Name:"missing hello timestamp", Hello:missingTime, Status:Status("1.3")),
  (Name:"invalid hello timestamp", Hello:invalidTime, Status:Status("1.3")),
  (Name:"invalid status version", Hello:goodHello, Status:Status("1.x"))
 };
 foreach(var scenario in cases)
 {
  UiPipeClient.Clock=1_200_000_000UL;
  FakeTransport.Cancel=new CancellationTokenSource();
  FakeTransport.Sessions.Clear();
  var heldEnvelope=new TaskCompletionSource<byte[]>(TaskCreationOptions.RunContinuationsAsynchronously);
  FakeTransport.Sessions.Enqueue(new Session(Now(scenario.Hello),Now(scenario.Status),heldEnvelope.Task));
  var sessionClient=new UiPipeClientExtract();
  var sessionWindow=new MainWindowExtract(sessionClient);
  sessionWindow.PrepareForEventProbe();
  int publishedStatuses=0;
  var observed=new TaskCompletionSource<PipeEventKind>(TaskCreationOptions.RunContinuationsAsynchronously);
  sessionClient.StatusChanged+=item=>{
   if(item.Kind==PipeEventKind.Status)Interlocked.Increment(ref publishedStatuses);
   sessionWindow.OnEvent(sessionClient,item);
   if(item.Kind is PipeEventKind.Status or PipeEventKind.Disconnected)observed.TrySetResult(item.Kind);
  };
  Task worker=sessionClient.RunAsync(FakeTransport.Cancel.Token);
  try
  {
   bool gotEvent=observed.Task.Wait(TimeSpan.FromSeconds(3));
   bool disconnectedFirst=gotEvent&&observed.Task.Result==PipeEventKind.Disconnected;
   bool retired=disconnectedFirst&&worker.Wait(TimeSpan.FromSeconds(3));
   C(disconnectedFirst&&retired&&Volatile.Read(ref publishedStatuses)==0&&
     sessionWindow.Speed=="--"&&sessionWindow.Automation=="offline",
     scenario.Name+" disconnects before publishing a status");
  }
  finally
  {
   FakeTransport.Cancel.Cancel();
   heldEnvelope.TrySetResult(Array.Empty<byte>());
   try{if(!worker.Wait(TimeSpan.FromSeconds(3)))throw new Exception("invalid-envelope worker did not retire");}
   finally{FakeTransport.Cancel.Dispose();}
  }
 }
}


{
 UiPipeClient.Clock=1_200_000_000UL;
 string firstMajorStatus=Status("1.3");
 string nextMajorStatus=firstMajorStatus.Replace("\"speed_mps\":10","\"speed_mps\":20");
 C(nextMajorStatus!=firstMajorStatus,"major probe second status fixture changed");
 var majorCases=new[]{
  (Name:"config 2.0", Type:"config", Version:"2.0", Continue:false),
  (Name:"unknown 2.0", Type:"new_event", Version:"2.0", Continue:false),
  (Name:"config 1.2", Type:"config", Version:"1.2", Continue:true),
  (Name:"unknown 1.4", Type:"new_event", Version:"1.4", Continue:true)
 };
 foreach(var scenario in majorCases)
 {
  FakeTransport.Cancel=new CancellationTokenSource();
  FakeTransport.Sessions.Clear();
  var heldMajor=new TaskCompletionSource<byte[]>(TaskCreationOptions.RunContinuationsAsynchronously);
  string incoming=JsonSerializer.Serialize(new{type=scenario.Type,version=scenario.Version,id="p-99",
   timestamp="1100000000",payload=new{config=new{target_speed_mps=0}}});
  FakeTransport.Sessions.Enqueue(new Session(Now(Ack("1.3")),Now(firstMajorStatus),Now(incoming),
   Now(nextMajorStatus),heldMajor.Task));
  var majorClient=new UiPipeClientExtract();
  var majorWindow=new MainWindowExtract(majorClient);
  majorWindow.PrepareForEventProbe();
  var observedMajor=new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
  int publishedMajor=0;
  string firstSpeed="";
  majorClient.StatusChanged+=item=>{
   majorWindow.OnEvent(majorClient,item);
   if(item.Kind==PipeEventKind.Status)
   {
    int count=Interlocked.Increment(ref publishedMajor);
    if(count==1)firstSpeed=majorWindow.Speed;
    else if(count==2)observedMajor.TrySetResult("second-status");
   }
   if(item.Kind==PipeEventKind.Disconnected)observedMajor.TrySetResult("disconnected");
  };
  Task majorWorker=majorClient.RunAsync(FakeTransport.Cancel.Token);
  try
  {
   bool observed=observedMajor.Task.Wait(TimeSpan.FromSeconds(3));
   string outcome=observed?observedMajor.Task.Result:"timeout";
   bool retired=scenario.Continue||(outcome=="disconnected"&&majorWorker.Wait(TimeSpan.FromSeconds(3)));
   bool continued=outcome=="second-status"&&Volatile.Read(ref publishedMajor)==2&&majorWindow.Speed=="72";
   bool disconnected=outcome=="disconnected"&&Volatile.Read(ref publishedMajor)==1&&
    majorWindow.Speed=="--"&&majorWindow.Automation=="offline";
   C(retired&&firstSpeed=="36"&&(scenario.Continue?continued:disconnected),
    "incompatible event major disconnects or compatible 1.x continues: "+scenario.Name);
  }
  finally
  {
   FakeTransport.Cancel.Cancel();
   heldMajor.TrySetResult(Array.Empty<byte>());
   try{if(!majorWorker.Wait(TimeSpan.FromSeconds(3)))throw new Exception("major worker did not retire");}
   finally{FakeTransport.Cancel.Dispose();}
  }
 }
}

UiPipeClient.Clock=1_200_000_000UL;FakeTransport.Cancel=new CancellationTokenSource();
try
{
 foreach(string code in new[]{"TELEMETRY_STALE","CONTROL_UNAVAILABLE"})
 {
  UiPipeClient.Clock=1_200_000_000UL;
  var etaClient=new UiPipeClientExtract();var etaWindow=new MainWindowExtract(etaClient);
  etaWindow.PrepareForEventProbe();
  etaWindow.OnEvent(etaClient,new PipeEvent(1,1,1,PipeEventKind.Status,report with{ErrorCode=code}));
  string expected=code=="TELEMETRY_STALE"?"unavailable":"0:05:00";
  C(etaWindow.Eta==expected,"applied report uses navigation error veto: "+code);
  etaWindow.NavigationTick();
  C(etaWindow.Eta==expected,"navigation timer preserves error veto: "+code);
  if(code=="CONTROL_UNAVAILABLE")
  {
   UiPipeClient.Clock=1_250_000_001UL;
   etaWindow.NavigationTick();
   C(etaWindow.Eta=="unavailable","navigation timer expires formerly fresh control-unavailable ETA");
  }
 }
}
finally{FakeTransport.Cancel.Cancel();FakeTransport.Cancel.Dispose();}


{
 UiPipeClient.Clock=1_200_000_000UL;UiPipeClient.ClockThrows=false;UiPipeClient.ThrowOnClockCall=0;
 FakeTransport.Cancel=new CancellationTokenSource();
 var rejectedClient=new UiPipeClientExtract();var rejectedWindow=new MainWindowExtract(rejectedClient);rejectedWindow.PrepareForEventProbe();
 UiStatus b=UiStatusProtocol.ParseStatus(Bytes(Status("1.3")),"1.3");
 UiStatus low=b with{TimestampNs=1_150_000_000UL,TelemetrySnapshotTimestampNs=1_100_000_000UL,
  NavigationTimeSampleTimestampNs=1_100_000_000UL,AgeS=.05,SpeedMps=10};
 UiStatus future=b with{TimestampNs=1_230_000_000UL,TelemetrySnapshotTimestampNs=1_220_000_000UL,
  NavigationTimeSampleTimestampNs=1_220_000_000UL,AgeS=.01,SpeedMps=20,NavigationTimeS=600,
  State="manual_override",ErrorCode="MANUAL_OVERRIDE"};
 UiStatus recovery=b with{TimestampNs=1_230_000_000UL,TelemetrySnapshotTimestampNs=1_150_000_000UL,
  NavigationTimeSampleTimestampNs=1_150_000_000UL,AgeS=.08,SpeedMps=15};
 bool transientEta=false,copyTaken=false;
 string copyDuring="";
 try{
  rejectedWindow.OnEvent(rejectedClient,new PipeEvent(1,1,1,PipeEventKind.Status,low));
  C(rejectedWindow.Speed=="36"&&rejectedWindow.Eta=="0:05:00","future probe initial valid display");
  UiPipeClient.ClockSequence.Enqueue(1_200_000_000UL);UiPipeClient.ClockSequence.Enqueue(1_240_000_000UL);
  UiPipeClient.Clock=1_240_000_000UL;
  Action? hook=null;
  hook=()=>{
   FakeTransport.OnSetText=null;
   try{
    if(!copyTaken){copyTaken=true;copyDuring=rejectedWindow.Copy();}
    if(rejectedWindow.Eta=="0:10:00")transientEta=true;
   }finally{FakeTransport.OnSetText=hook;}
  };
  FakeTransport.OnSetText=hook;
  rejectedWindow.OnEvent(rejectedClient,new PipeEvent(1,1,2,PipeEventKind.Status,future));
  FakeTransport.OnSetText=null;
  C(ReferenceEquals(rejectedWindow.RawLatest,future)&&rejectedWindow.Speed=="--"&&rejectedWindow.Eta=="unavailable",
   "rejected raw status retained but final display expired");
  Console.WriteLine($"FUTURE_REENTRY transientEta={transientEta} copyOldSpeed={copyDuring.Contains("speed: 36")} copyNewAge={copyDuring.Contains("age: 0.010")} copyUnknown={copyDuring.Contains("speed: --")&&copyDuring.Contains("age: unknown")}");
  C(copyTaken&&!transientEta&&copyDuring.Contains("speed: --")&&copyDuring.Contains("age: unknown"),
   "rejected future status never renders temporary ETA or mixed Copy values");
  rejectedWindow.OnEvent(rejectedClient,new PipeEvent(1,1,3,PipeEventKind.Status,recovery));
  C(rejectedWindow.Speed=="54"&&rejectedWindow.Eta=="0:05:00"&&rejectedWindow.Copy().Contains("speed: 54"),
   "later valid status restores normal presentation");
 }
 finally{FakeTransport.OnSetText=null;UiPipeClient.ClockSequence.Clear();FakeTransport.Cancel.Cancel();FakeTransport.Cancel.Dispose();}
}
foreach(bool throwSecond in new[]{false,true})
{
 UiPipeClient.Clock=1_200_000_000UL;UiPipeClient.ClockThrows=false;UiPipeClient.ThrowOnClockCall=0;
 FakeTransport.Cancel=new CancellationTokenSource();
 var faultClient=new UiPipeClientExtract();var faultWindow=new MainWindowExtract(faultClient);faultWindow.PrepareForEventProbe();
 UiStatus b=UiStatusProtocol.ParseStatus(Bytes(Status("1.3")),"1.3");
 UiStatus low=b with{TimestampNs=1_150_000_000UL,TelemetrySnapshotTimestampNs=1_100_000_000UL,
  NavigationTimeSampleTimestampNs=1_100_000_000UL,AgeS=.05,SpeedMps=10};
 UiStatus future=b with{TimestampNs=1_230_000_000UL,TelemetrySnapshotTimestampNs=1_220_000_000UL,
  NavigationTimeSampleTimestampNs=1_220_000_000UL,AgeS=.01,SpeedMps=20};
 try{
  faultWindow.OnEvent(faultClient,new PipeEvent(1,1,1,PipeEventKind.Status,low));
  int previousCalls=UiPipeClient.ClockCalls;
  UiPipeClient.ClockSequence.Enqueue(1_200_000_000UL);
  if(throwSecond)UiPipeClient.ThrowOnClockCall=previousCalls+2;
  else UiPipeClient.ClockSequence.Enqueue(0);
  UiPipeClient.Clock=1_240_000_000UL;
  faultWindow.OnEvent(faultClient,new PipeEvent(1,1,2,PipeEventKind.Status,future));
  C(UiPipeClient.ClockCalls==previousCalls+2&&faultWindow.ClockFaulted&&ReferenceEquals(faultWindow.RawLatest,future)&&
   faultWindow.Speed=="--"&&faultWindow.Eta=="unavailable"&&faultWindow.Copy().Contains("age: unknown"),
   "second sample remains observed and fault-latched "+throwSecond);
  UiPipeClient.ThrowOnClockCall=0;
  UiStatus later=low with{TimestampNs=1_230_000_000UL,TelemetrySnapshotTimestampNs=1_150_000_000UL,
   NavigationTimeSampleTimestampNs=1_150_000_000UL,AgeS=.08,SpeedMps=15};
  faultWindow.OnEvent(faultClient,new PipeEvent(1,1,3,PipeEventKind.Status,later));
  C(faultWindow.ClockFaulted&&faultWindow.Speed=="--"&&faultWindow.Eta=="unavailable",
   "latched clock fault survives later valid status "+throwSecond);
  var resetClient=new UiPipeClientExtract();var resetWindow=new MainWindowExtract(resetClient);resetWindow.PrepareForEventProbe();
  resetWindow.OnEvent(resetClient,new PipeEvent(1,1,1,PipeEventKind.Status,later));
  C(!resetWindow.ClockFaulted&&resetWindow.Speed=="54"&&resetWindow.Eta=="0:05:00",
   "new window recovers after a prior clock fault "+throwSecond);
 }
 finally{UiPipeClient.ThrowOnClockCall=0;UiPipeClient.ClockSequence.Clear();FakeTransport.Cancel.Cancel();FakeTransport.Cancel.Dispose();}
}

return $"PASS {n} focused event lifecycle assertions; production methods extracted, fake external dependencies";
}
}
'@

$prefix='#nullable enable'+[char]10+'using System; using System.Linq; using System.Collections.Generic; using System.Collections.Concurrent; using System.Threading; using System.Threading.Tasks;'+[char]10
$candidate=$prefix+$protocol+[char]10+$setupTypes+[char]10+$head+[char]10+$run+$middle+[char]10+$copy+$apply+$fresh+$expired+$refresh+$timer+$record+$connect+$start+$restart+$exit+$stop+$closing+$processExited+[char]10+'}'
$compiled=$candidate+[char]10+$tail
$hash=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($candidate)))
$compiledHash=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($compiled)))
Write-Output "SOURCE_AND_FAKE_SHA256=$hash"
Write-Output "COMPILED_SOURCE_SHA256=$compiledHash"
Add-Type -TypeDefinition $compiled -ErrorAction Stop
$focusCasesJson = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'setup-focus-status.json'))
[ETS2AP.Ui.Probe]::Run($focusCasesJson)
