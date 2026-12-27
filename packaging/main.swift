// Mac 应用的外壳：启动后台程序，用一个窗口显示页面。关掉窗口就全部退出。
import Cocoa
import WebKit

final class App: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    private var window: NSWindow!
    private var web: WKWebView!
    private let server = Process(), input = Pipe(), output = Pipe()
    private var log = "", opened = false, quitting = false

    func applicationDidFinishLaunching(_ note: Notification) {
        NSApp.mainMenu = menu()
        let conf = WKWebViewConfiguration()
        conf.mediaTypesRequiringUserActionForPlayback = []          // 单词要能自动发音
        web = WKWebView(frame: .zero, configuration: conf)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsMagnification = true
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1440, height: 900),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "词根拼词"
        window.minSize = NSSize(width: 820, height: 600)
        window.contentView = web
        window.center()
        window.setFrameAutosaveName("main")
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(web)
        NSApp.activate(ignoringOtherApps: true)
        start()
    }

    private func start() {
        server.executableURL = Bundle.main.resourceURL!.appendingPathComponent("server/engwords-server")
        server.arguments = ["--app"]
        server.environment = ProcessInfo.processInfo.environment.merging(["PYTHONIOENCODING": "utf-8"]) { $1 }
        server.standardInput = input              // 这一头断开，后台就跟着退出
        server.standardOutput = output
        server.standardError = output
        output.fileHandleForReading.readabilityHandler = { [weak self] file in
            let data = file.availableData
            if data.isEmpty { file.readabilityHandler = nil; return }
            DispatchQueue.main.async { self?.heard(String(decoding: data, as: UTF8.self)) }
        }
        server.terminationHandler = { [weak self] _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self?.stopped() }
        }
        do { try server.run() } catch { fail(error.localizedDescription) }
    }

    private func heard(_ text: String) {
        log = String((log + text).suffix(4000))
        guard !opened, let at = log.range(of: #"http://127\.0\.0\.1:\d+(?=\D)"#, options: .regularExpression),
              let url = URL(string: String(log[at])) else { return }
        opened = true
        web.load(URLRequest(url: url))
    }

    private func stopped() {
        if quitting || (opened && server.terminationStatus == 0) { return }     // 已经有一个在运行时，它自己会正常退出
        fail(log)
    }

    private func fail(_ why: String) {
        let a = NSAlert()
        a.alertStyle = .critical
        a.messageText = "词根拼词没有启动成功"
        a.informativeText = why.isEmpty ? "请退出后重新打开。" : String(why.suffix(800))
        a.addButton(withTitle: "退出")
        a.runModal()
        NSApp.terminate(nil)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { true }

    func applicationWillTerminate(_ note: Notification) {
        quitting = true
        try? input.fileHandleForWriting.close()
        let end = Date().addingTimeInterval(3)               // 等它把记录存好
        while server.isRunning && Date() < end { usleep(20_000) }
        if server.isRunning { server.terminate() }
    }

    // 外面的网页交给浏览器打开
    func webView(_ web: WKWebView, decidePolicyFor act: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = act.request.url, let scheme = url.scheme, scheme.hasPrefix("http"), url.host != "127.0.0.1" else { return decisionHandler(.allow) }
        NSWorkspace.shared.open(url)
        decisionHandler(.cancel)
    }

    func webView(_ web: WKWebView, createWebViewWith conf: WKWebViewConfiguration, for act: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = act.request.url { NSWorkspace.shared.open(url) }
        return nil
    }

    func webViewWebContentProcessDidTerminate(_ web: WKWebView) { web.reload() }

    // 菜单：没有“编辑”菜单，复制粘贴的快捷键就不起作用
    @objc private func reload() { web.reload() }
    @objc private func bigger() { web.pageZoom = min(web.pageZoom + 0.1, 2) }
    @objc private func smaller() { web.pageZoom = max(web.pageZoom - 0.1, 0.6) }
    @objc private func actual() { web.pageZoom = 1 }

    private func menu() -> NSMenu {
        func sub(_ title: String, _ items: [NSMenuItem]) -> NSMenuItem {
            let m = NSMenu(title: title), top = NSMenuItem()
            items.forEach(m.addItem)
            top.submenu = m
            return top
        }
        func item(_ title: String, _ action: Selector, _ key: String, _ mask: NSEvent.ModifierFlags = .command, mine: Bool = false) -> NSMenuItem {
            let i = NSMenuItem(title: title, action: action, keyEquivalent: key)
            i.keyEquivalentModifierMask = mask
            if mine { i.target = self }
            return i
        }
        let all = NSMenu()
        all.addItem(sub("词根拼词", [
            item("关于词根拼词", #selector(NSApplication.orderFrontStandardAboutPanel(_:)), ""), .separator(),
            item("隐藏", #selector(NSApplication.hide(_:)), "h"), .separator(),
            item("退出", #selector(NSApplication.terminate(_:)), "q")]))
        all.addItem(sub("编辑", [
            item("撤销", Selector(("undo:")), "z"), item("重做", Selector(("redo:")), "z", [.command, .shift]), .separator(),
            item("剪切", #selector(NSText.cut(_:)), "x"), item("复制", #selector(NSText.copy(_:)), "c"),
            item("粘贴", #selector(NSText.paste(_:)), "v"), item("全选", #selector(NSText.selectAll(_:)), "a")]))
        all.addItem(sub("显示", [
            item("重新载入", #selector(reload), "r", mine: true), .separator(),
            item("放大", #selector(bigger), "=", mine: true), item("缩小", #selector(smaller), "-", mine: true),
            item("实际大小", #selector(actual), "0", mine: true), .separator(),
            item("进入全屏幕", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control])]))
        all.addItem(sub("窗口", [
            item("最小化", #selector(NSWindow.performMiniaturize(_:)), "m"), item("关闭", #selector(NSWindow.performClose(_:)), "w")]))
        return all
    }
}

let app = NSApplication.shared, delegate = App()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
