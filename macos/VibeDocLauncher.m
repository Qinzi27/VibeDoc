// VibeDoc Native macOS Desktop Launcher (Cocoa + WKWebView)
// 自动托管本地 Python 后端 (app.py --no-window --port 8765)，支持热重载监听、原生文件夹选择与标准 macOS 快捷键。

#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>

static NSString *const kVibeDocPort = @"8765";
static NSString *const kVibeDocWindowTitle = @"VibeDoc · 多语言架构渲染编辑器";

@interface AppDelegate : NSObject <NSApplicationDelegate, WKUIDelegate>
@property (nonatomic, strong) NSWindow *window;
@property (nonatomic, strong) WKWebView *webView;
@property (nonatomic, strong) NSTask *serverTask;
@property (nonatomic, strong) NSTimer *watchTimer;
@property (nonatomic, copy) NSString *workspaceDir;
@property (nonatomic, assign) double lastMaxMtime;
@property (nonatomic, assign) double lastAppPyMtime;
@end

@implementation AppDelegate

- (NSArray<NSString *> *)watchedFiles {
    return @[
        @"app.py",
        @"core/agent_runner.py",
        @"core/collab.py",
        @"core/languages.py",
        @"core/parser.py",
        @"core/project.py",
        @"core/watcher.py",
        @"ui/index.html",
        @"ui/style.css",
        @"ui/themes.js",
        @"ui/theme-studio.js",
        @"ui/renderers.js",
        @"ui/lab.js",
        @"ui/main.js",
        @"ui/icon.png",
    ];
}

- (double)mtimeForRelPath:(NSString *)relPath {
    NSString *fullPath = [self.workspaceDir stringByAppendingPathComponent:relPath];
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

- (void)stopBackendServer {
    if (self.serverTask) {
        if ([self.serverTask isRunning]) {
            [self.serverTask terminate];
        }
        self.serverTask = nil;
    }
    NSTask *pkill = [[NSTask alloc] init];
    pkill.executableURL = [NSURL fileURLWithPath:@"/usr/bin/pkill"];
    pkill.arguments = @[@"-f", @"app.py --no-window"];
    [pkill launchAndReturnError:nil];
    [pkill waitUntilExit];
}

- (void)startBackendServer {
    [self stopBackendServer];

    NSString *appPy = [self.workspaceDir stringByAppendingPathComponent:@"app.py"];
    if (![[NSFileManager defaultManager] fileExistsAtPath:appPy]) {
        return;
    }

    NSTask *task = [[NSTask alloc] init];
    task.executableURL = [NSURL fileURLWithPath:@"/usr/bin/python3"];
    task.currentDirectoryURL = [NSURL fileURLWithPath:self.workspaceDir];
    task.arguments = @[appPy, @"--no-window", @"--port", kVibeDocPort];
    task.standardOutput = [NSFileHandle fileHandleWithNullDevice];
    task.standardError = [NSFileHandle fileHandleWithNullDevice];

    NSError *err = nil;
    if ([task launchAndReturnError:&err]) {
        self.serverTask = task;
    }
}

- (void)reloadWebViewAndFocus {
    long ts = (long)[[NSDate date] timeIntervalSince1970];
    NSString *urlStr = [NSString stringWithFormat:@"http://127.0.0.1:%@/?t=%ld", kVibeDocPort, ts];
    NSURL *url = [NSURL URLWithString:urlStr];
    NSURLRequest *req = [NSURLRequest requestWithURL:url
                                         cachePolicy:NSURLRequestReloadIgnoringLocalCacheData
                                     timeoutInterval:15.0];
    [self.webView loadRequest:req];
    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
}

- (void)loadWhenServerReadyAttempt:(NSInteger)attempt {
    NSURL *healthURL = [NSURL URLWithString:[NSString stringWithFormat:@"http://127.0.0.1:%@/api/workspace", kVibeDocPort]];
    NSURLSessionDataTask *probe = [[NSURLSession sharedSession] dataTaskWithURL:healthURL completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        NSHTTPURLResponse *httpResp = (NSHTTPURLResponse *)response;
        if (!error && httpResp && httpResp.statusCode == 200) {
            dispatch_async(dispatch_get_main_queue(), ^{
                [self reloadWebViewAndFocus];
            });
            return;
        }
        if (attempt < 25) {
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(120 * NSEC_PER_MSEC)), dispatch_get_main_queue(), ^{
                [self loadWhenServerReadyAttempt:attempt + 1];
            });
        } else {
            dispatch_async(dispatch_get_main_queue(), ^{
                [self reloadWebViewAndFocus];
            });
        }
    }];
    [probe resume];
}

- (void)setupMainMenu {
    NSMenu *mainMenu = [[NSMenu alloc] init];

    // App Menu
    NSMenuItem *appMenuItem = [[NSMenuItem alloc] init];
    NSMenu *appMenu = [[NSMenu alloc] initWithTitle:@"VibeDoc"];
    [appMenu addItemWithTitle:@"重新加载 VibeDoc" action:@selector(reloadWebViewAndFocus) keyEquivalent:@"r"];
    [appMenu addItem:[NSMenuItem separatorItem]];
    [appMenu addItemWithTitle:@"退出 VibeDoc" action:@selector(terminate:) keyEquivalent:@"q"];
    [appMenuItem setSubmenu:appMenu];
    [mainMenu addItem:appMenuItem];

    // Edit Menu (enables Cmd+C/V/X/A/Z inside WKWebView)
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
    [editMenuItem setSubmenu:editMenu];
    [mainMenu addItem:editMenuItem];

    // Window Menu
    NSMenuItem *winMenuItem = [[NSMenuItem alloc] init];
    NSMenu *winMenu = [[NSMenu alloc] initWithTitle:@"窗口"];
    [winMenu addItemWithTitle:@"最小化" action:@selector(performMiniaturize:) keyEquivalent:@"m"];
    [winMenu addItemWithTitle:@"关闭窗口" action:@selector(performClose:) keyEquivalent:@"w"];
    [winMenuItem setSubmenu:winMenu];
    [mainMenu addItem:winMenuItem];

    [NSApp setMainMenu:mainMenu];
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    NSString *bundlePath = [[NSBundle mainBundle] bundlePath];
    self.workspaceDir = [bundlePath stringByDeletingLastPathComponent];

    NSString *iconPath = [[NSBundle mainBundle] pathForResource:@"AppIcon" ofType:@"icns"];
    if (iconPath) {
        NSImage *icon = [[NSImage alloc] initWithContentsOfFile:iconPath];
        if (icon) [NSApp setApplicationIconImage:icon];
    }

    [self setupMainMenu];
    [self startBackendServer];

    NSRect frame = NSMakeRect(0, 0, 1240, 800);
    NSWindowStyleMask style = NSWindowStyleMaskTitled
                            | NSWindowStyleMaskClosable
                            | NSWindowStyleMaskMiniaturizable
                            | NSWindowStyleMaskResizable;
    self.window = [[NSWindow alloc] initWithContentRect:frame
                                              styleMask:style
                                                backing:NSBackingStoreBuffered
                                                  defer:NO];
    [self.window setTitle:kVibeDocWindowTitle];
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
    [self.window setContentView:self.webView];

    self.lastMaxMtime = [self computeWatchedMtime];
    self.lastAppPyMtime = [self mtimeForRelPath:@"app.py"];

    [self loadWhenServerReadyAttempt:0];

    __weak typeof(self) weakSelf = self;
    self.watchTimer = [NSTimer scheduledTimerWithTimeInterval:1.2 repeats:YES block:^(NSTimer * _Nonnull timer) {
        __strong typeof(weakSelf) strongSelf = weakSelf;
        if (!strongSelf) return;
        double currentMax = [strongSelf computeWatchedMtime];
        double currentAppPy = [strongSelf mtimeForRelPath:@"app.py"];
        if (currentAppPy > strongSelf.lastAppPyMtime + 0.001) {
            strongSelf.lastAppPyMtime = currentAppPy;
            strongSelf.lastMaxMtime = currentMax;
            [strongSelf startBackendServer];
            [strongSelf loadWhenServerReadyAttempt:0];
        } else if (currentMax > strongSelf.lastMaxMtime + 0.001) {
            strongSelf.lastMaxMtime = currentMax;
            [strongSelf reloadWebViewAndFocus];
        }
    }];
}

- (BOOL)applicationShouldHandleReopen:(NSApplication *)sender hasVisibleWindows:(BOOL)flag {
    if (!flag) {
        [self.window makeKeyAndOrderFront:nil];
    }
    [self reloadWebViewAndFocus];
    return YES;
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender {
    return YES;
}

- (void)applicationWillTerminate:(NSNotification *)notification {
    [self.watchTimer invalidate];
    self.watchTimer = nil;
    [self stopBackendServer];
}

#pragma mark - WKUIDelegate

- (void)webView:(WKWebView *)webView
runJavaScriptAlertPanelWithMessage:(NSString *)message
initiatedByFrame:(WKFrameInfo *)frame
completionHandler:(void (^)(void))completionHandler {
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
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        AppDelegate *delegate = [[AppDelegate alloc] init];
        app.delegate = delegate;
        [app run];
    }
    return 0;
}
