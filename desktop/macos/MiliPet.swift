import AppKit
import WebKit

// The chat is a separate window, so showing it never resizes or moves the pet.
func petChatFrame(pet: NSRect, screen: NSRect) -> NSRect {
    let width = min(CGFloat(350), screen.width)
    let height = min(CGFloat(325), screen.height)
    let right = pet.midX >= screen.midX
    let x = min(max(right ? pet.maxX - width : pet.minX, screen.minX), screen.maxX - width)
    let above = pet.maxY + 8 + height <= screen.maxY
    let desiredY = above ? pet.maxY + 8 : pet.minY - height - 8
    let y = min(max(desiredY, screen.minY), screen.maxY - height)
    return NSRect(x:x, y:y, width:width, height:height)
}

final class PetPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    private var dragOffset: NSPoint?
    private var dragStart: NSPoint?
    private var didDrag = false
    var onContextMenu: ((NSEvent) -> Void)?
    var onDragStart: (() -> Void)?
    var onClick: (() -> Void)?
    var onActivity: (() -> Void)?

    // Drag positioning adapted from alpacachen/MyDesktopPet (MIT).
    // See MYDESKTOPPET-LICENSE.txt.
    override func sendEvent(_ event: NSEvent) {
        let p = event.locationInWindow
        let onPet = NSRect(x:0, y:20, width:155, height:145).contains(p)
        if (event.type == .rightMouseDown || (event.type == .leftMouseDown && event.modifierFlags.contains(.control))) && onPet {
            onContextMenu?(event)
            return
        }
        if event.type == .leftMouseDown && onPet {
            onActivity?()
            let mouse = NSEvent.mouseLocation
            dragOffset = NSPoint(x:mouse.x - frame.minX, y:mouse.y - frame.minY)
            dragStart = mouse
            didDrag = false
            return
        } else if event.type == .leftMouseDragged, let offset = dragOffset {
            let mouse = NSEvent.mouseLocation
            if let start = dragStart, !didDrag {
                guard hypot(mouse.x-start.x, mouse.y-start.y) >= 5 else { return }
                didDrag = true
                onDragStart?()
            }
            var origin = NSPoint(x:mouse.x-offset.x, y:mouse.y-offset.y)
            if let screen = NSScreen.screens.first(where: { $0.frame.contains(mouse) })?.visibleFrame {
                origin.x = min(max(origin.x, screen.minX), screen.maxX-frame.width)
                origin.y = min(max(origin.y, screen.minY), screen.maxY-frame.height)
            }
            setFrameOrigin(origin)
            return
        } else if event.type == .leftMouseUp {
            let tracked = dragOffset != nil
            dragOffset = nil
            dragStart = nil
            if tracked {
                if !didDrag { onClick?() }
                didDrag = false
                return
            }
        }
        super.sendEvent(event)
    }
}

final class ChatPanel: NSPanel {
    override var canBecomeKey: Bool { true }
}

final class PetApp: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate, NSWindowDelegate {
    private var panel: PetPanel!
    private var web: WKWebView!
    private var chatPanel: NSPanel!
    private var chatWeb: WKWebView!
    private var status: NSStatusItem!
    private var timer: Timer?
    private var visibilityTimer: Timer?
    private var outsideClickMonitor: Any?
    private let home = URL(string:"http://127.0.0.1:18788/static/pet/desktop.html?surface=chat&v=10")!
    private let petHome = URL(string:"http://127.0.0.1:18788/static/pet/pet-display.html?v=9")!

    private func configurePanel(_ panel: NSPanel) {
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.level = .floating
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.hidesOnDeactivate = false
    }

    private func createWeb(size: NSSize) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        configuration.userContentController.add(self, name:"pet")
        let view = WKWebView(frame:NSRect(origin:.zero, size:size), configuration:configuration)
        view.autoresizingMask = [.width, .height]
        view.setValue(false, forKey:"drawsBackground")
        view.navigationDelegate = self
        return view
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        let screen = NSScreen.main?.visibleFrame ?? NSRect(x:0, y:0, width:1200, height:800)
        let rect = NSRect(x:screen.maxX-175, y:screen.minY+28, width:155, height:175)
        panel = PetPanel(contentRect:rect, styleMask:[.borderless], backing:.buffered, defer:false)
        configurePanel(panel)
        web = createWeb(size:rect.size)
        panel.contentView = web
        panel.onActivity = { [weak self] in self?.web.evaluateJavaScript("window.petUserActivity && window.petUserActivity()", completionHandler:nil) }
        panel.onDragStart = { [weak self] in self?.collapseChat() }
        panel.onClick = { [weak self] in
            guard let self = self else { return }
            self.web.evaluateJavaScript("window.petReact && window.petReact()", completionHandler:nil)
            self.toggleChat()
        }
        panel.onContextMenu = { [weak self] event in
            guard let self = self else { return }
            let menu = NSMenu()
            let item = NSMenuItem(title:"关闭米粒小助手", action:#selector(self.hidePet), keyEquivalent:"")
            item.target = self
            menu.addItem(item)
            NSMenu.popUpContextMenu(menu, with:event, for:self.web)
        }
        let chatRect = petChatFrame(pet:rect, screen:screen)
        chatPanel = ChatPanel(contentRect:chatRect, styleMask:[.borderless], backing:.buffered, defer:false)
        // The chat window receives text input and is never dragged as a pet.
        configurePanel(chatPanel)
        chatPanel.delegate = self
        chatWeb = createWeb(size:chatRect.size)
        chatPanel.contentView = chatWeb
        web.load(URLRequest(url:petHome))
        chatWeb.load(URLRequest(url:home))

        status = NSStatusBar.system.statusItem(withLength:NSStatusItem.variableLength)
        status.button?.title = "米粒"
        let menu = NSMenu()
        menu.addItem(NSMenuItem(title:"连接米粒", action:#selector(connect), keyEquivalent:""))
        menu.addItem(NSMenuItem(title:"显示米粒", action:#selector(showPet), keyEquivalent:""))
        menu.addItem(NSMenuItem(title:"隐藏米粒", action:#selector(hidePet), keyEquivalent:""))
        menu.addItem(NSMenuItem(title:"重新连接本机服务", action:#selector(reload), keyEquivalent:""))
        menu.addItem(.separator())
        menu.addItem(NSMenuItem(title:"退出米粒桌宠", action:#selector(quit), keyEquivalent:"q"))
        for item in menu.items where item.action != nil { item.target = self }
        status.menu = menu
        timer = Timer.scheduledTimer(withTimeInterval:6, repeats:true) { [weak self] _ in
            self?.chatWeb.evaluateJavaScript("window.petSync && window.petSync()", completionHandler:nil)
        }
        visibilityTimer = Timer.scheduledTimer(withTimeInterval:0.75, repeats:true) { [weak self] _ in
            self?.chatWeb.evaluateJavaScript("window.petSyncVisibility && window.petSyncVisibility()", completionHandler:nil)
        }
        outsideClickMonitor = NSEvent.addGlobalMonitorForEvents(matching:[.leftMouseDown,.rightMouseDown]) { [weak self] _ in
            guard let self = self, self.chatPanel.isVisible else { return }
            let p = NSEvent.mouseLocation
            if !self.chatPanel.frame.contains(p) && !self.panel.frame.contains(p) { self.collapseChat() }
        }
    }

    private func collapseChat() {
        chatWeb.evaluateJavaScript("window.petCollapse && window.petCollapse()", completionHandler:nil)
        chatPanel.orderOut(nil)
    }

    private func toggleChat() {
        if chatPanel.isVisible { collapseChat() }
        else { chatWeb.evaluateJavaScript("window.petOpenChat && window.petOpenChat()", completionHandler:nil) }
    }

    func windowDidResignKey(_ notification: Notification) {
        guard notification.object as? NSWindow === chatPanel else { return }
        // Clicking the pet should toggle once, rather than close and reopen it.
        DispatchQueue.main.asyncAfter(deadline:.now()+0.1) { [weak self] in
            guard let self = self, self.chatPanel.isVisible, !self.chatPanel.isKeyWindow else { return }
            if !self.panel.frame.contains(NSEvent.mouseLocation) { self.collapseChat() }
        }
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let data = message.body as? [String:Any], let action = data["action"] as? String else { return }
        if action == "toggleChat", message.webView === web {
            toggleChat()
        } else if action == "activity", message.webView === chatWeb {
            web.evaluateJavaScript("window.petUserActivity && window.petUserActivity()", completionHandler:nil)
        } else if action == "visibility", message.webView === chatWeb, let visible = data["visible"] as? Bool {
            if visible && !panel.isVisible {
                let screen = panel.screen?.visibleFrame ?? NSScreen.main?.visibleFrame ?? panel.frame
                var frame = panel.frame
                frame.origin.x = max(screen.minX, screen.maxX-frame.width-20)
                frame.origin.y = min(max(frame.minY, screen.minY), screen.maxY-frame.height)
                panel.setFrame(frame, display:true, animate:false)
                panel.orderFrontRegardless()
                web.evaluateJavaScript("window.petHintShow && window.petHintShow()", completionHandler:nil)
            }
            if !visible {
                web.evaluateJavaScript("window.petPauseIdle && window.petPauseIdle()", completionHandler:nil)
                collapseChat(); panel.orderOut(nil)
            }
        } else if action == "resize", message.webView === chatWeb, let expanded = data["expanded"] as? Bool {
            if expanded {
                let screen = panel.screen?.visibleFrame ?? NSScreen.main?.visibleFrame ?? panel.frame
                chatPanel.setFrame(petChatFrame(pet:panel.frame, screen:screen), display:true, animate:false)
                chatPanel.makeKeyAndOrderFront(nil)
                chatWeb.evaluateJavaScript("if (!document.getElementById('chat').hidden) document.getElementById('message').focus()", completionHandler:nil)
            } else { chatPanel.orderOut(nil) }
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url=action.request.url, url.scheme == "http", url.host == "127.0.0.1", url.port == 18788 else { decisionHandler(.cancel); return }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if webView === web && panel.isVisible {
            web.evaluateJavaScript("window.petHintShow && window.petHintShow()", completionHandler:nil)
        }
    }

    @objc private func connect() { chatWeb.evaluateJavaScript("window.petShowSetup && window.petShowSetup()", completionHandler:nil) }
    @objc private func showPet() { chatWeb.evaluateJavaScript("window.petSetVisible && window.petSetVisible(true)", completionHandler:nil) }
    @objc private func hidePet() { chatWeb.evaluateJavaScript("window.petSetVisible && window.petSetVisible(false)", completionHandler:nil) }
    @objc private func reload() { web.load(URLRequest(url:petHome)); chatWeb.load(URLRequest(url:home)) }
    @objc private func quit() { NSApp.terminate(nil) }
}

let app = NSApplication.shared
let delegate = PetApp()
app.delegate = delegate
app.run()
