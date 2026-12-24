// VibeDoc Native macOS Desktop Launcher (Cocoa + WKWebView)
// 支持两种运行模式：
// 1. 独立发行模式 (Standalone .app)：自动加载 Bundle 内 Resources/app 与内嵌 Python (Resources/python/bin/python3)，无需本机安装 Python。
// 2. 源码开发模式 (Dev Workspace)：自动回退到 .app 同级目录的 app.py 与系统 Python，支持热重载监听。

#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#import <arpa/inet.h>
#import <netinet/in.h>
#import <signal.h>
#import <sys/socket.h>
#import <unistd.h>

static const uint16_t kVibeDocPreferredPort = 8765;
static NSString *const kVibeDocWindowTitle = @"VibeDoc · 多语言架构渲染编辑器";

static uint16_t VibeDocBindLoopbackPort(uint16_t port) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return 0;

    int reuse = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse));

    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = htons(port);

    if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) != 0) {
        close(fd);
        return 0;
    }

    socklen_t len = sizeof(addr);
    uint16_t chosen = port;
    if (getsockname(fd, (struct sockaddr *)&addr, &len) == 0) {
        chosen = ntohs(addr.sin_port);
    }
    close(fd);
    return chosen;
}

static uint16_t VibeDocPickAvailablePort(uint16_t preferredPort) {
    uint16_t p = VibeDocBindLoopbackPort(preferredPort);
    if (p > 0) return p;
    p = VibeDocBindLoopbackPort(0);
    return p > 0 ? p : preferredPort;
}

@interface AppDelegate : NSObject <NSApplicationDelegate, WKUIDelegate, WKNavigationDelegate>
@property (nonatomic, strong) NSWindow *window;
@property (nonatomic, strong) WKWebView *webView;
@property (nonatomic, strong) NSTask *serverTask;
@property (nonatomic, strong) NSPipe *stderrPipe;
@property (nonatomic, strong) NSMutableString *stderrLog;
@property (nonatomic, strong) NSTimer *watchTimer;
@property (nonatomic, copy) NSString *appDir;
@property (nonatomic, assign) BOOL isPackagedMode;
@property (nonatomic, assign) BOOL usingBundledPython;
@property (nonatomic, assign) uint16_t serverPort;
@property (nonatomic, assign) double lastMaxMtime;
@property (nonatomic, assign) double lastAppPyMtime;
@property (nonatomic, assign) BOOL startupErrorShown;
@end

@implementation AppDelegate

- (NSArray<NSString *> *)watchedFiles {
    return @[
        @"app.py",
        @"core/agent_runner.py",
        @"core/arch_engine.py",
        @"core/backlog.py",
        @"core/candidate_tests.py",
        @"core/collab.py",
        @"core/content_adapters.py",
        @"core/flowchart_blueprint.py",
        @"core/languages.py",
        @"core/parser.py",
        @"core/pbmc_reference.py",
        @"core/platform_utils.py",
        @"core/project.py",
        @"core/git_snapshot.py",
        @"core/git_impact.py",
        @"core/git_changes.py",
        @"core/git_tasks.py",
        @"core/git_history_view.py",
        @"core/git_operations.py",
        @"core/project_map.py",
        @"core/map_layout.py",
        @"core/map_rules.py",
        @"core/mcp_server.py",
        @"core/protocol_import.py",
        @"core/qc_preview.py",
        @"core/remote_ssh.py",
        @"core/review_crossfile.py",
        @"core/review_impact.py",
        @"core/review_architecture.py",
        @"core/review_merge.py",
        @"core/review_service.py",
        @"core/review_store.py",
        @"core/updater.py",
        @"core/watcher.py",
        @"core/workspace_collab.py",
        @"ui/index.html",
        @"ui/tokens.css",
        @"ui/style.css",
        @"ui/layout.css",
        @"ui/review-compare.css",
        @"ui/review-impact.css",
        @"ui/review-architecture.css",
        @"ui/review.css",
        @"ui/module-graph.css",
        @"ui/map-canvas.css",
        @"ui/map-diff.css",
        @"ui/map-heat.css",
        @"ui/map-health.css",
        @"ui/map-health-trend.css",
        @"ui/map-regression.css",
        @"ui/map-architecture.css",
        @"ui/map-timeline.css",
        @"ui/map-git.css",
        @"ui/git-history-view.css",
        @"ui/git-operations.css",
        @"ui/git-content-diff.css",
        @"ui/git-workbench.css",
        @"ui/project-map.css",
        @"ui/map-rules.css",
        @"ui/flowchart-studio.css",
        @"ui/remote-ssh.css",
        @"ui/icons.js",
        @"ui/themes.js",
        @"ui/theme-studio.js",
        @"ui/renderers.js",
        @"ui/content-index.js",
        @"ui/content-nav.js",
        @"ui/content-nav.css",
        @"ui/table-explorer.js",
        @"ui/table-explorer.css",
        @"ui/flowchart-studio.js",
        @"ui/review-compare.js",
        @"ui/review-impact.js",
        @"ui/map-rules.js",
        @"ui/map-rules-view.js",
        @"ui/review-architecture.js",
        @"ui/review.js",
        @"ui/module-graph.js",
        @"ui/map-canvas.js",
        @"ui/map-diff.js",
        @"ui/map-layout.js",
        @"ui/map-heat.js",
        @"ui/map-health.js",
        @"ui/map-health-view.js",
        @"ui/map-health-trend.js",
        @"ui/map-regressions.js",
        @"ui/map-regression-view.js",
        @"ui/map-regression-monitor.js",
        @"ui/map-trend-series.js",
        @"ui/map-health-trend-view.js",
        @"ui/map-architecture.js",
        @"ui/map-timeline.js",
        @"ui/map-architecture-view.js",
        @"ui/map-git.js",
        @"ui/git-history-view.js",
        @"ui/git-operations.js",
        @"ui/git-content-diff.js",
        @"ui/git-workbench.js",
        @"ui/project-map.js",
        @"ui/backlog.js",
        @"ui/guide.js",
        @"ui/lab.js",
        @"ui/layout.js",
        @"ui/updater.js",
        @"ui/protocol-import.js",
        @"ui/remote-ssh.js",
        @"ui/command-palette.js",
        @"ui/settings-menu.js",
        @"ui/desktop-ux.js",
        @"ui/main.js",
        @"ui/icon.png",
    ];
}

- (double)mtimeForRelPath:(NSString *)relPath {
    NSString *fullPath = [self.appDir stringByAppendingPathComponent:relPath];
    NSDictionary *attrs = [[NSFileManager defaultManager] attributesOfItemAtPath:fullPath error:nil];
    NSDate *modDate = attrs[NSFileModificationDate];
    return modDate ? [modDate timeIntervalSince1970] : 0.0;
}

- (double)computeWatchedMtime {
    double maxMtime = 0.0;
    for (NSString *rel in [self watchedFiles]) {
        double t = [self mtimeForRelPath:rel];
        if (t > maxMtime) maxMtime = t;
    }
    return maxMtime;
}

- (void)resolveAppDirectory {
    NSFileManager *fm = [NSFileManager defaultManager];
    NSString *resPath = [[NSBundle mainBundle] resourcePath];
    NSString *bundledAppDir = [resPath stringByAppendingPathComponent:@"app"];
    NSString *bundledAppPy = [bundledAppDir stringByAppendingPathComponent:@"app.py"];

    if (resPath && [fm fileExistsAtPath:bundledAppPy]) {
        self.appDir = bundledAppDir;
        self.isPackagedMode = YES;
        return;
    }

    NSString *bundlePath = [[NSBundle mainBundle] bundlePath];
    self.appDir = [bundlePath stringByDeletingLastPathComponent];
    self.isPackagedMode = NO;
}

- (NSString *)resolvePythonExecutable {
    NSFileManager *fm = [NSFileManager defaultManager];
    NSString *resPath = [[NSBundle mainBundle] resourcePath];
    if (resPath) {
        NSArray<NSString *> *bundledCandidates = @[
            [resPath stringByAppendingPathComponent:@"python/bin/python3"],
            [resPath stringByAppendingPathComponent:@"python/bin/python3.12"],
        ];
        for (NSString *cand in bundledCandidates) {
            if ([fm isExecutableFileAtPath:cand]) {
                self.usingBundledPython = YES;
                return cand;
            }
        }
    }

    self.usingBundledPython = NO;
    NSArray<NSString *> *systemCandidates = @[
        @"/opt/homebrew/bin/python3",
        @"/usr/local/bin/python3",
        @"/usr/bin/python3",
    ];
    for (NSString *cand in systemCandidates) {
        if ([fm isExecutableFileAtPath:cand]) {
            return cand;
        }
    }
    return nil;
}

- (void)showFatalStartupAlert:(NSString *)title detail:(NSString *)detail {
    if (self.startupErrorShown) return;
    self.startupErrorShown = YES;
    dispatch_async(dispatch_get_main_queue(), ^{
        NSAlert *alert = [[NSAlert alloc] init];
        alert.alertStyle = NSAlertStyleCritical;
        alert.messageText = title ?: @"VibeDoc 启动失败";
        alert.informativeText = detail ?: @"";
        [alert addButtonWithTitle:@"退出"];
        [alert runModal];
        [NSApp terminate:nil];
    });
}

- (void)stopBackendServer {
    if (self.stderrPipe) {
        self.stderrPipe.fileHandleForReading.readabilityHandler = nil;
        self.stderrPipe = nil;
    }
    if (self.serverTask) {
        NSTask *task = self.serverTask;
        self.serverTask = nil;
        if ([task isRunning]) {
            pid_t childPid = task.processIdentifier;
            [task terminate];
            NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:0.6];
            while ([task isRunning] && [deadline timeIntervalSinceNow] > 0) {
                usleep(20000);
            }
            if ([task isRunning] && childPid > 0) {
                kill(childPid, SIGKILL);
            }
        }
    }
}

- (BOOL)startBackendServer {
    [self stopBackendServer];

    NSString *appPy = [self.appDir stringByAppendingPathComponent:@"app.py"];
    if (![[NSFileManager defaultManager] fileExistsAtPath:appPy]) {
        [self showFatalStartupAlert:@"未找到 VibeDoc 后端入口 (app.py)"
                             detail:[NSString stringWithFormat:@"期望路径：%@\n\n请重新下载完整的 VibeDoc 应用包。", appPy]];
        return NO;
    }

    NSString *pythonExe = [self resolvePythonExecutable];
    if (!pythonExe) {
        [self showFatalStartupAlert:@"未找到可用的 Python 3 运行时"
                             detail:@"独立安装包应内置 Python 运行时；若为开发模式，请安装 Python 3.9+（Homebrew 或 Apple Command Line Tools）。"];
        return NO;
    }

    self.serverPort = VibeDocPickAvailablePort(kVibeDocPreferredPort);
    self.stderrLog = [NSMutableString string];

    NSTask *task = [[NSTask alloc] init];
    task.executableURL = [NSURL fileURLWithPath:pythonExe];
    task.currentDirectoryURL = [NSURL fileURLWithPath:self.appDir];
    task.arguments = @[
        appPy,
        @"--no-window",
        @"--port", [NSString stringWithFormat:@"%u", self.serverPort],
        @"--parent-pid", [NSString stringWithFormat:@"%d", getpid()],
    ];

    NSMutableDictionary<NSString *, NSString *> *env = [[[NSProcessInfo processInfo] environment] mutableCopy];
    env[@"PYTHONUTF8"] = @"1";
    env[@"PYTHONIOENCODING"] = @"utf-8";
    env[@"PYTHONUNBUFFERED"] = @"1";
    if (self.usingBundledPython) {
        env[@"PYTHONNOUSERSITE"] = @"1";
        [env removeObjectForKey:@"PYTHONHOME"];
        [env removeObjectForKey:@"PYTHONPATH"];
    }
    if (self.isPackagedMode) {
        env[@"VIBEDOC_PACKAGED"] = @"1";
    }
    task.environment = env;

    task.standardOutput = [NSFileHandle fileHandleWithNullDevice];
    NSPipe *errPipe = [NSPipe pipe];
    task.standardError = errPipe;
    self.stderrPipe = errPipe;

    __weak typeof(self) weakSelf = self;
    errPipe.fileHandleForReading.readabilityHandler = ^(NSFileHandle *handle) {
        NSData *chunk = [handle availableData];
        if (chunk.length == 0) {
            handle.readabilityHandler = nil;
            return;
        }
        NSString *text = [[NSString alloc] initWithData:chunk encoding:NSUTF8StringEncoding];
        if (!text) return;
        dispatch_async(dispatch_get_main_queue(), ^{
            __strong typeof(weakSelf) strongSelf = weakSelf;
            if (!strongSelf) return;
            [strongSelf.stderrLog appendString:text];
            if (strongSelf.stderrLog.length > 4000) {
                [strongSelf.stderrLog deleteCharactersInRange:NSMakeRange(0, strongSelf.stderrLog.length - 4000)];
            }
        });
    };

    NSError *err = nil;
    if (![task launchAndReturnError:&err]) {
        [self showFatalStartupAlert:@"启动 VibeDoc 本地服务失败"
                             detail:err.localizedDescription ?: @"无法启动内置 Python 进程。"];
        return NO;
    }

    self.serverTask = task;
    return YES;
}

- (void)renderLoadingPlaceholder {
    NSString *html = @"<!doctype html><html><head><meta charset='utf-8'>"
                      "<style>html,body{margin:0;height:100%;display:flex;align-items:center;justify-content:center;"
                      "background:#f7f7f5;color:#292a30;font-family:-apple-system,BlinkMacSystemFont,sans-serif;}"
                      "@media(prefers-color-scheme:dark){html,body{background:#17181c;color:#e8e9ed;}.s{color:#9299a4;}}"
                      ".box{text-align:center;}.t{font-size:17px;font-weight:600;letter-spacing:-0.01em;margin-bottom:6px;}"
                      ".s{font-size:12.5px;color:#737780;}</style></head>"
                      "<body><div class='box'><div class='t'>VibeDoc</div>"
                      "<div class='s'>正在启动本地工作区 · Designed for Human &amp; AI</div></div></body></html>";
    [self.webView loadHTMLString:html baseURL:nil];
}

- (void)reloadWebViewAndFocus {
    if (self.serverPort == 0) return;
    long ts = (long)[[NSDate date] timeIntervalSince1970];
    NSString *urlStr = [NSString stringWithFormat:@"http://127.0.0.1:%u/?t=%ld", self.serverPort, ts];
    NSURL *url = [NSURL URLWithString:urlStr];
    NSURLRequest *req = [NSURLRequest requestWithURL:url
                                         cachePolicy:NSURLRequestReloadIgnoringLocalCacheData
                                     timeoutInterval:15.0];
    // 仅清理 WebKit 磁盘与内存静态资源缓存，保留 LocalStorage（主题与布局偏好）
    NSSet<NSString *> *cacheTypes = [NSSet setWithObjects:
                                     WKWebsiteDataTypeDiskCache,
                                     WKWebsiteDataTypeMemoryCache,
                                     nil];
    __weak typeof(self) weakSelf = self;
    [[WKWebsiteDataStore defaultDataStore] removeDataOfTypes:cacheTypes
                                               modifiedSince:[NSDate distantPast]
                                           completionHandler:^{
        dispatch_async(dispatch_get_main_queue(), ^{
            __strong typeof(weakSelf) strongSelf = weakSelf;
            if (!strongSelf) return;
            [strongSelf.webView loadRequest:req];
            [strongSelf.window makeKeyAndOrderFront:nil];
            [NSApp activateIgnoringOtherApps:YES];
        });
    }];
}

- (void)loadWhenServerReadyAttempt:(NSInteger)attempt {
    if (self.serverTask && ![self.serverTask isRunning]) {
        NSString *tail = self.stderrLog.length > 0 ? self.stderrLog : @"后台进程提前退出。";
        [self showFatalStartupAlert:@"VibeDoc 本地服务启动异常" detail:tail];
        return;
    }

    NSURL *healthURL = [NSURL URLWithString:[NSString stringWithFormat:@"http://127.0.0.1:%u/api/health", self.serverPort]];
    NSURLSessionDataTask *probe = [[NSURLSession sharedSession] dataTaskWithURL:healthURL
                                                              completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        (void)data;
        NSHTTPURLResponse *httpResp = (NSHTTPURLResponse *)response;
        if (!error && httpResp && httpResp.statusCode == 200) {
            dispatch_async(dispatch_get_main_queue(), ^{
                [self reloadWebViewAndFocus];
            });
            return;
        }
        if (attempt < 60) {
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(100 * NSEC_PER_MSEC)), dispatch_get_main_queue(), ^{
                [self loadWhenServerReadyAttempt:attempt + 1];
            });
        } else {
            NSString *tail = self.stderrLog.length > 0
                ? self.stderrLog
                : @"等待本地服务就绪超时（http://127.0.0.1）。";
            [self showFatalStartupAlert:@"VibeDoc 本地服务未响应" detail:tail];
        }
    }];
    [probe resume];
}

- (void)dispatchMenuAction:(NSMenuItem *)sender {
    NSString *actionId = [sender.representedObject isKindOfClass:[NSString class]] ? sender.representedObject : nil;
    if (!actionId.length) return;
    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    if (self.webView) {
        NSString *escaped = [actionId stringByReplacingOccurrencesOfString:@"'" withString:@"\\'"];
        NSString *js = [NSString stringWithFormat:@"window.VibeMenuBar && window.VibeMenuBar.execAction('%@');", escaped];
        [self.webView evaluateJavaScript:js completionHandler:nil];
    }
}

- (NSMenuItem *)addActionItemToMenu:(NSMenu *)menu
                              title:(NSString *)title
                           actionId:(NSString *)actionId
                                key:(NSString *)key
                               mask:(NSEventModifierFlags)mask {
    NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:title
                                                  action:@selector(dispatchMenuAction:)
                                           keyEquivalent:(key ?: @"")];
    item.target = self;
    item.representedObject = actionId;
    if (key.length > 0 && mask != 0) {
        item.keyEquivalentModifierMask = mask;
    }
    [menu addItem:item];
    return item;
}

- (void)setupMainMenu {
    NSMenu *mainMenu = [[NSMenu alloc] init];

    // 1. App Menu (VibeDoc)
    NSMenuItem *appMenuItem = [[NSMenuItem alloc] init];
    NSMenu *appMenu = [[NSMenu alloc] initWithTitle:@"VibeDoc"];
    [self addActionItemToMenu:appMenu title:@"关于 VibeDoc" actionId:@"help:about" key:@"" mask:0];
    [appMenu addItem:[NSMenuItem separatorItem]];
    [self addActionItemToMenu:appMenu title:@"设置…" actionId:@"file:settings" key:@"," mask:NSEventModifierFlagCommand];
    [self addActionItemToMenu:appMenu title:@"检查更新…" actionId:@"file:check-updates" key:@"" mask:0];
    [appMenu addItem:[NSMenuItem separatorItem]];
    [appMenu addItemWithTitle:@"重新加载 VibeDoc" action:@selector(reloadWebViewAndFocus) keyEquivalent:@"r"];
    [appMenu addItem:[NSMenuItem separatorItem]];
    [appMenu addItemWithTitle:@"隐藏 VibeDoc" action:@selector(hide:) keyEquivalent:@"h"];
    [appMenu addItemWithTitle:@"退出 VibeDoc" action:@selector(terminate:) keyEquivalent:@"q"];
    [appMenuItem setSubmenu:appMenu];
    [mainMenu addItem:appMenuItem];

    // 2. File Menu (文件)
    NSMenuItem *fileMenuItem = [[NSMenuItem alloc] init];
    NSMenu *fileMenu = [[NSMenu alloc] initWithTitle:@"文件"];
    [self addActionItemToMenu:fileMenu title:@"新建文档" actionId:@"file:new" key:@"n" mask:NSEventModifierFlagCommand];
    [self addActionItemToMenu:fileMenu title:@"打开项目文件夹…" actionId:@"file:open-folder" key:@"o" mask:NSEventModifierFlagCommand];
    [self addActionItemToMenu:fileMenu title:@"输入 / 粘贴项目路径" actionId:@"file:paste-path" key:@"" mask:0];
    [fileMenu addItem:[NSMenuItem separatorItem]];
    [self addActionItemToMenu:fileMenu title:@"一键导入 @AI 协作规范…" actionId:@"file:import-protocol" key:@"" mask:0];
    [fileMenu addItem:[NSMenuItem separatorItem]];
    [self addActionItemToMenu:fileMenu title:@"保存当前修改" actionId:@"file:save" key:@"s" mask:NSEventModifierFlagCommand];
    [self addActionItemToMenu:fileMenu title:@"重新加载当前文档" actionId:@"file:reload-doc" key:@"" mask:0];
    [fileMenu addItem:[NSMenuItem separatorItem]];
    [self addActionItemToMenu:fileMenu title:@"恢复默认示例项目" actionId:@"file:reset-workspace" key:@"" mask:0];
    [fileMenuItem setSubmenu:fileMenu];
    [mainMenu addItem:fileMenuItem];

    // 3. Edit Menu (编辑 — enables native Cmd+C/V/X/A/Z inside WKWebView)
    NSMenuItem *editMenuItem = [[NSMenuItem alloc] init];
    NSMenu *editMenu = [[NSMenu alloc] initWithTitle:@"编辑"];
    [editMenu addItemWithTitle:@"撤销" action:@selector(undo:) keyEquivalent:@"z"];
    NSMenuItem *redoItem = [[NSMenuItem alloc] initWithTitle:@"重做" action:@selector(redo:) keyEquivalent:@"Z"];
    redoItem.keyEquivalentModifierMask = NSEventModifierFlagCommand | NSEventModifierFlagShift;
    [editMenu addItem:redoItem];
    [editMenu addItem:[NSMenuItem separatorItem]];
    [editMenu addItemWithTitle:@"剪切" action:@selector(cut:) keyEquivalent:@"x"];
    [editMenu addItemWithTitle:@"拷贝" action:@selector(copy:) keyEquivalent:@"c"];
    [editMenu addItemWithTitle:@"粘贴" action:@selector(paste:) keyEquivalent:@"v"];
    [editMenu addItemWithTitle:@"全选" action:@selector(selectAll:) keyEquivalent:@"a"];
    [editMenu addItem:[NSMenuItem separatorItem]];
    [self addActionItemToMenu:editMenu title:@"搜索项目文件" actionId:@"edit:find-files" key:@"f" mask:NSEventModifierFlagCommand];
    [self addActionItemToMenu:editMenu title:@"命令面板…" actionId:@"edit:command-palette" key:@"k" mask:NSEventModifierFlagCommand];
    [editMenuItem setSubmenu:editMenu];
    [mainMenu addItem:editMenuItem];

    // 4. View Menu (视图)
    NSMenuItem *viewMenuItem = [[NSMenuItem alloc] init];
    NSMenu *viewMenu = [[NSMenu alloc] initWithTitle:@"视图"];
    [self addActionItemToMenu:viewMenu title:@"架构渲染" actionId:@"view:blocks" key:@"1" mask:NSEventModifierFlagCommand];
    [self addActionItemToMenu:viewMenu title:@"流程图" actionId:@"view:flowchart" key:@"2" mask:NSEventModifierFlagCommand];
    [self addActionItemToMenu:viewMenu title:@"纯文本源码" actionId:@"view:raw" key:@"3" mask:NSEventModifierFlagCommand];
    [self addActionItemToMenu:viewMenu title:@"变更审查" actionId:@"view:review" key:@"4" mask:NSEventModifierFlagCommand];
    [self addActionItemToMenu:viewMenu title:@"协作 Lab" actionId:@"view:lab" key:@"5" mask:NSEventModifierFlagCommand];
    [self addActionItemToMenu:viewMenu title:@"项目架构" actionId:@"view:project" key:@"6" mask:NSEventModifierFlagCommand];
    [viewMenu addItem:[NSMenuItem separatorItem]];
    [self addActionItemToMenu:viewMenu title:@"显示 / 隐藏左侧目录栏" actionId:@"view:toggle-left" key:@"b" mask:NSEventModifierFlagCommand];
    [self addActionItemToMenu:viewMenu title:@"显示 / 隐藏右侧检查器" actionId:@"view:toggle-right" key:@"\\" mask:NSEventModifierFlagCommand];
    [self addActionItemToMenu:viewMenu title:@"专注阅读模式" actionId:@"view:toggle-focus" key:@"F" mask:(NSEventModifierFlagCommand | NSEventModifierFlagShift)];
    [viewMenu addItem:[NSMenuItem separatorItem]];
    [self addActionItemToMenu:viewMenu title:@"切换浅色 / 深色外观" actionId:@"view:toggle-color-mode" key:@"" mask:0];
    [self addActionItemToMenu:viewMenu title:@"外观与主题设置…" actionId:@"view:appearance-settings" key:@"" mask:0];
    [viewMenu addItem:[NSMenuItem separatorItem]];
    NSMenuItem *fsItem = [[NSMenuItem alloc] initWithTitle:@"进入全屏" action:@selector(toggleFullScreen:) keyEquivalent:@"f"];
    fsItem.keyEquivalentModifierMask = NSEventModifierFlagCommand | NSEventModifierFlagControl;
    [viewMenu addItem:fsItem];
    [viewMenuItem setSubmenu:viewMenu];
    [mainMenu addItem:viewMenuItem];

    // 5. Window Menu (窗口)
    NSMenuItem *winMenuItem = [[NSMenuItem alloc] init];
    NSMenu *winMenu = [[NSMenu alloc] initWithTitle:@"窗口"];
    [winMenu addItemWithTitle:@"最小化" action:@selector(performMiniaturize:) keyEquivalent:@"m"];
    [winMenu addItemWithTitle:@"缩放" action:@selector(performZoom:) keyEquivalent:@""];
    [winMenu addItem:[NSMenuItem separatorItem]];
    [self addActionItemToMenu:winMenu title:@"待定事项" actionId:@"window:panel-backlog" key:@"" mask:0];
    [self addActionItemToMenu:winMenu title:@"使用指南与协议速查" actionId:@"window:panel-guide" key:@"" mask:0];
    [self addActionItemToMenu:winMenu title:@"主题工作室" actionId:@"window:panel-theme" key:@"" mask:0];
    [winMenu addItem:[NSMenuItem separatorItem]];
    [self addActionItemToMenu:winMenu title:@"重置默认分栏布局" actionId:@"window:reset-layout" key:@"" mask:0];
    [winMenu addItem:[NSMenuItem separatorItem]];
    [winMenu addItemWithTitle:@"关闭窗口" action:@selector(performClose:) keyEquivalent:@"w"];
    [winMenuItem setSubmenu:winMenu];
    [mainMenu addItem:winMenuItem];

    // 6. Help Menu (帮助)
    NSMenuItem *helpMenuItem = [[NSMenuItem alloc] init];
    NSMenu *helpMenu = [[NSMenu alloc] initWithTitle:@"帮助"];
    [self addActionItemToMenu:helpMenu title:@"VibeDoc 使用指南" actionId:@"help:guide" key:@"" mask:0];
    [self addActionItemToMenu:helpMenu title:@"键盘快捷键速查" actionId:@"help:shortcuts" key:@"" mask:0];
    [helpMenu addItem:[NSMenuItem separatorItem]];
    [self addActionItemToMenu:helpMenu title:@"检查软件更新…" actionId:@"help:updates" key:@"" mask:0];
    [helpMenuItem setSubmenu:helpMenu];
    [mainMenu addItem:helpMenuItem];

    [NSApp setMainMenu:mainMenu];
    [NSApp setWindowsMenu:winMenu];
    [NSApp setHelpMenu:helpMenu];
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    (void)notification;
    [self resolveAppDirectory];

    NSString *iconPath = [[NSBundle mainBundle] pathForResource:@"AppIcon" ofType:@"icns"];
    if (iconPath) {
        NSImage *icon = [[NSImage alloc] initWithContentsOfFile:iconPath];
        if (icon) [NSApp setApplicationIconImage:icon];
    }

    [self setupMainMenu];

    NSRect frame = NSMakeRect(0, 0, 1280, 820);
    NSWindowStyleMask style = NSWindowStyleMaskTitled
                            | NSWindowStyleMaskClosable
                            | NSWindowStyleMaskMiniaturizable
                            | NSWindowStyleMaskResizable;
    self.window = [[NSWindow alloc] initWithContentRect:frame
                                              styleMask:style
                                                backing:NSBackingStoreBuffered
                                                  defer:NO];
    [self.window setTitle:kVibeDocWindowTitle];
    [self.window setMinSize:NSMakeSize(860, 560)];
    [self.window center];

    WKWebViewConfiguration *cfg = [[WKWebViewConfiguration alloc] init];
    WKUserContentController *ucc = [[WKUserContentController alloc] init];
    WKUserScript *nativeFlag = [[WKUserScript alloc] initWithSource:@"window.__VIBEDOC_NATIVE_APP__ = true;"
                                                      injectionTime:WKUserScriptInjectionTimeAtDocumentStart
                                                   forMainFrameOnly:YES];
    [ucc addUserScript:nativeFlag];
    cfg.userContentController = ucc;

    self.webView = [[WKWebView alloc] initWithFrame:self.window.contentView.bounds configuration:cfg];
    self.webView.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    self.webView.UIDelegate = self;
    self.webView.navigationDelegate = self;
    [self.window setContentView:self.webView];
    [self renderLoadingPlaceholder];
    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];

    if (![self startBackendServer]) {
        return;
    }

    [self loadWhenServerReadyAttempt:0];

    // 仅在源码开发模式下启用文件监听热重载，发行包零额外轮询开销
    if (!self.isPackagedMode) {
        self.lastMaxMtime = [self computeWatchedMtime];
        self.lastAppPyMtime = [self mtimeForRelPath:@"app.py"];

        __weak typeof(self) weakSelf = self;
        self.watchTimer = [NSTimer scheduledTimerWithTimeInterval:1.2 repeats:YES block:^(NSTimer * _Nonnull timer) {
            (void)timer;
            __strong typeof(weakSelf) strongSelf = weakSelf;
            if (!strongSelf) return;
            double currentMax = [strongSelf computeWatchedMtime];
            double currentAppPy = [strongSelf mtimeForRelPath:@"app.py"];
            if (currentAppPy > strongSelf.lastAppPyMtime + 0.001) {
                strongSelf.lastAppPyMtime = currentAppPy;
                strongSelf.lastMaxMtime = currentMax;
                if ([strongSelf startBackendServer]) {
                    [strongSelf loadWhenServerReadyAttempt:0];
                }
            } else if (currentMax > strongSelf.lastMaxMtime + 0.001) {
                strongSelf.lastMaxMtime = currentMax;
                [strongSelf reloadWebViewAndFocus];
            }
        }];
    }
}

- (BOOL)applicationShouldHandleReopen:(NSApplication *)sender hasVisibleWindows:(BOOL)flag {
    (void)sender;
    if (!flag) {
        [self.window makeKeyAndOrderFront:nil];
    }
    [NSApp activateIgnoringOtherApps:YES];
    return YES;
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender {
    (void)sender;
    return YES;
}

- (void)applicationWillTerminate:(NSNotification *)notification {
    (void)notification;
    [self.watchTimer invalidate];
    self.watchTimer = nil;
    [self stopBackendServer];
}

#pragma mark - WKNavigationDelegate

- (BOOL)isLocalVibeDocURL:(NSURL *)url {
    if (!url) return YES;
    NSString *scheme = url.scheme.lowercaseString;
    if ([scheme isEqualToString:@"about"] || [scheme isEqualToString:@"blob"] || [scheme isEqualToString:@"data"]) {
        return YES;
    }
    NSString *host = url.host.lowercaseString;
    return ([host isEqualToString:@"127.0.0.1"] || [host isEqualToString:@"localhost"]);
}

- (void)webView:(WKWebView *)webView
decidePolicyForNavigationAction:(WKNavigationAction *)navigationAction
decisionHandler:(void (^)(WKNavigationActionPolicy))decisionHandler {
    (void)webView;
    NSURL *url = navigationAction.request.URL;
    BOOL isMainFrame = (navigationAction.targetFrame == nil) || navigationAction.targetFrame.isMainFrame;
    if (isMainFrame && url && ![self isLocalVibeDocURL:url] &&
        ([url.scheme.lowercaseString isEqualToString:@"http"] ||
         [url.scheme.lowercaseString isEqualToString:@"https"] ||
         [url.scheme.lowercaseString isEqualToString:@"mailto"])) {
        [[NSWorkspace sharedWorkspace] openURL:url];
        decisionHandler(WKNavigationActionPolicyCancel);
        return;
    }
    decisionHandler(WKNavigationActionPolicyAllow);
}

#pragma mark - WKUIDelegate

- (WKWebView *)webView:(WKWebView *)webView
createWebViewWithConfiguration:(WKWebViewConfiguration *)configuration
   forNavigationAction:(WKNavigationAction *)navigationAction
        windowFeatures:(WKWindowFeatures *)windowFeatures {
    (void)webView;
    (void)configuration;
    (void)windowFeatures;
    NSURL *url = navigationAction.request.URL;
    if (url && ![self isLocalVibeDocURL:url]) {
        [[NSWorkspace sharedWorkspace] openURL:url];
    } else if (url) {
        [self.webView loadRequest:navigationAction.request];
    }
    return nil;
}

- (void)webView:(WKWebView *)webView
runJavaScriptAlertPanelWithMessage:(NSString *)message
initiatedByFrame:(WKFrameInfo *)frame
completionHandler:(void (^)(void))completionHandler {
    (void)webView;
    (void)frame;
    NSAlert *alert = [[NSAlert alloc] init];
    alert.messageText = @"VibeDoc";
    alert.informativeText = message ?: @"";
    [alert addButtonWithTitle:@"好"];
    [alert runModal];
    completionHandler();
}

- (void)webView:(WKWebView *)webView
runJavaScriptConfirmPanelWithMessage:(NSString *)message
initiatedByFrame:(WKFrameInfo *)frame
completionHandler:(void (^)(BOOL result))completionHandler {
    (void)webView;
    (void)frame;
    NSAlert *alert = [[NSAlert alloc] init];
    alert.messageText = @"VibeDoc";
    alert.informativeText = message ?: @"";
    [alert addButtonWithTitle:@"确定"];
    [alert addButtonWithTitle:@"取消"];
    NSModalResponse resp = [alert runModal];
    completionHandler(resp == NSAlertFirstButtonReturn);
}

- (void)webView:(WKWebView *)webView
runJavaScriptTextInputPanelWithPrompt:(NSString *)prompt
defaultText:(NSString *)defaultText
initiatedByFrame:(WKFrameInfo *)frame
completionHandler:(void (^)(NSString * _Nullable result))completionHandler {
    (void)webView;
    (void)frame;
    if ([prompt isEqualToString:@"__VIBEDOC_PICK_FOLDER__"]) {
        NSOpenPanel *panel = [NSOpenPanel openPanel];
        panel.canChooseFiles = NO;
        panel.canChooseDirectories = YES;
        panel.allowsMultipleSelection = NO;
        panel.prompt = @"选择文件夹";
        panel.message = @"请选择要使用 VibeDoc 阅读的项目或 Skills 文件夹";
        if (defaultText.length > 0) {
            BOOL isDir = NO;
            if ([[NSFileManager defaultManager] fileExistsAtPath:defaultText isDirectory:&isDir] && isDir) {
                panel.directoryURL = [NSURL fileURLWithPath:defaultText];
            }
        }
        if ([panel runModal] == NSModalResponseOK) {
            NSURL *picked = panel.URLs.firstObject;
            completionHandler(picked ? picked.path : nil);
        } else {
            completionHandler(nil);
        }
        return;
    }

    NSAlert *alert = [[NSAlert alloc] init];
    alert.messageText = prompt ?: @"VibeDoc";
    [alert addButtonWithTitle:@"确定"];
    [alert addButtonWithTitle:@"取消"];
    NSTextField *input = [[NSTextField alloc] initWithFrame:NSMakeRect(0, 0, 320, 24)];
    input.stringValue = defaultText ?: @"";
    alert.accessoryView = input;
    [alert.window setInitialFirstResponder:input];
    NSModalResponse resp = [alert runModal];
    if (resp == NSAlertFirstButtonReturn) {
        completionHandler(input.stringValue);
    } else {
        completionHandler(nil);
    }
}

- (void)webView:(WKWebView *)webView
runOpenPanelWithParameters:(WKOpenPanelParameters *)parameters
initiatedByFrame:(WKFrameInfo *)frame
completionHandler:(void (^)(NSArray<NSURL *> * _Nullable URLs))completionHandler {
    (void)webView;
    (void)frame;
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.canChooseFiles = YES;
    panel.canChooseDirectories = parameters.allowsDirectories;
    panel.allowsMultipleSelection = parameters.allowsMultipleSelection;
    if ([panel runModal] == NSModalResponseOK) {
        completionHandler(panel.URLs);
    } else {
        completionHandler(nil);
    }
}

@end

int main(int argc, const char *argv[]) {
    (void)argc;
    (void)argv;
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        AppDelegate *delegate = [[AppDelegate alloc] init];
        app.delegate = delegate;
        [app run];
    }
    return 0;
}
