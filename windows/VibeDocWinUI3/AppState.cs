using System.ComponentModel;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace VibeDocWinUI3;

internal sealed record ThemeOption(string Id, string Name);
internal sealed record WorkspaceSnapshot
{
    public string CurrentFile { get; init; } = "";
    public bool IsDirty { get; init; }
    public string ActiveMode { get; init; } = "blocks";
    public bool LeftOpen { get; init; }
    public string LeftView { get; init; } = "files";
    public bool RightOpen { get; init; }
    public string RightTab { get; init; } = "backlog";
    public bool RightFloating { get; init; }
    public int BacklogCount { get; init; }
    public string ColorMode { get; init; } = "light";
    public string ThemeId { get; init; } = "";
    public ThemeOption[] Themes { get; init; } = [];
    public string Lang { get; init; } = "zh";
    public string BlockEditMode { get; init; } = "inline";
    public bool HoverTooltipEnabled { get; init; }
    public string WorkspaceName { get; init; } = "VibeDoc";
    public string WorkspacePath { get; init; } = "";
    public JsonObject? UpdateStatus { get; init; }
}

internal sealed class AppState : INotifyPropertyChanged
{
    private static readonly JsonSerializerOptions Options = new(JsonSerializerDefaults.Web);
    public WorkspaceSnapshot Workspace { get; private set; } = new();
    public JsonObject Update { get; private set; } = new();
    public event PropertyChangedEventHandler? PropertyChanged;

    public string Label(string zh, string en) => Workspace.Lang == "en" ? en : zh;

    public void Apply(JsonElement payload)
    {
        if (payload.Deserialize<WorkspaceSnapshot>(Options) is not { } snapshot) return;
        Workspace = snapshot;
        if (snapshot.UpdateStatus is not null) Update = snapshot.UpdateStatus;
        PropertyChanged?.Invoke(this, new(nameof(Workspace)));
    }

    public void ApplyUpdate(JsonObject update)
    {
        Update = update;
        PropertyChanged?.Invoke(this, new(nameof(Update)));
    }
}
