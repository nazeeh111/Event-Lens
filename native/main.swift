// Event Lens. A local WebKit window with a private, inherited pipe to the CPU engine.
import Cocoa
import WebKit
import UniformTypeIdentifiers

let files = FileManager.default
let environment = ProcessInfo.processInfo.environment

final class Desktop: NSObject, NSApplicationDelegate, WKScriptMessageHandlerWithReply, WKNavigationDelegate, WKUIDelegate {
    private var window: NSWindow!
    private var view: WKWebView!
    private var worker: Process?
    private let input = Pipe()
    private let writes = DispatchQueue(label: "org.eventlens.input")
    private var pending: [Int: (Any?, String?) -> Void] = [:]
    private var serial = 0
    private var closing = false
    private var home: URL!
    private var engine: URL!
    private var interpreter: URL!
    private var smokeFolder: URL?
    private var statusText: NSTextField!

    func applicationDidFinishLaunching(_ notification: Notification) {
        home = files.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!.appendingPathComponent("Event Lens")
        if let base = environment["EVENT_LENS_HOME"] { home = URL(fileURLWithPath: base) }
        if CommandLine.arguments.contains("--verify-bundle") {
            guard let dir = environment["EVENT_LENS_VERIFICATION_DIRECTORY"] else { exit(2) }
            smokeFolder = URL(fileURLWithPath: dir)
            home = smokeFolder
        }
        // Verification runs use the generated demo and a dedicated store.
        if smokeFolder != nil {
            DispatchQueue.main.asyncAfter(deadline:.now()+750) { self.fail("Desktop check timed out") }
        }
        let menu = NSMenu()
        let app = menu.addItem(withTitle:"Event Lens",action:nil,keyEquivalent:"")
        app.submenu = NSMenu()
        app.submenu?.addItem(withTitle:"Quit Event Lens",action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q")
        let edit = menu.addItem(withTitle:"Edit",action:nil,keyEquivalent:"")
        edit.submenu=NSMenu(title:"Edit")
        for (name,action,key) in [("Undo","undo:","z"),("Cut","cut:","x"),("Copy","copy:","c"),
                                  ("Paste","paste:","v"),("Select All","selectAll:","a")] {
            edit.submenu?.addItem(withTitle:name,action:NSSelectorFromString(action),keyEquivalent:key)
        }
        NSApp.mainMenu = menu
        let size = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1440, height: 900)
        let rect=smokeFolder == nil
            ? NSRect(x:0,y:0,width:min(1376,size.width-32),height:min(890,size.height-70))
            : NSRect(x:0,y:0,width:1376,height:890)
        window=NSWindow(contentRect: rect,styleMask:[.closable,.titled,.resizable,.miniaturizable],
                        backing:.buffered,defer:false)
        window.isReleasedWhenClosed=false
        window.minSize=NSSize(width:820,height:600)
        window.title="Event Lens"
        window.center()
        statusText=NSTextField(wrappingLabelWithString:"Opening the local video library…")
        statusText.frame=NSRect(x:48,y:rect.height/2,width:rect.width-96,height:64)
        statusText.alignment = .center
        statusText.font = .systemFont(ofSize:17,weight:.medium)
        window.contentView?.addSubview(statusText)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps:true)
        do { try launch() } catch { fail(error.localizedDescription) }
    }

    private func launch() throws {
        let project=Bundle.main.object(forInfoDictionaryKey:"EventLensInProject") as? Bool ?? false
        if project {
            engine=Bundle.main.bundleURL.deletingLastPathComponent().deletingLastPathComponent()
            interpreter=engine.appendingPathComponent(".runtime/app/bin/python")
            if !files.isExecutableFile(atPath:interpreter.path) {
                interpreter=engine.appendingPathComponent(".venv/bin/python")
            }
            guard files.isExecutableFile(atPath:interpreter.path) else {
                fail("Run sh install.sh in the project folder, then reopen Event Lens.")
                return
            }
        } else {
            let source=Bundle.main.resourceURL!.appendingPathComponent("engine")
            let build=Bundle.main.object(forInfoDictionaryKey:"EventLensSourceRevision") as? String ?? "1"
            engine=home.appendingPathComponent("runtime-"+build)
            interpreter=engine.appendingPathComponent(".runtime/app/bin/python")
            try files.createDirectory(at: home, withIntermediateDirectories:true)
            if !files.fileExists(atPath: engine.path) {
                try files.copyItem(at:source,to:engine)
            }
            if !files.fileExists(atPath:engine.appendingPathComponent("installed").path) {
                statusText.stringValue="Installing the local runtime and CPU models. First setup requires internet access and may take several minutes."
                let setup=Process()
                setup.executableURL=URL(fileURLWithPath:"/bin/sh")
                setup.arguments=["install.sh"]
                setup.currentDirectoryURL=engine
                var env=environment
                env["EVENT_LENS_HOME"]=home.path
                setup.environment=env
                let log=home.appendingPathComponent("setup.log")
                files.createFile(atPath:log.path,contents:nil,attributes:[.posixPermissions:0o600])
                let output=try FileHandle(forWritingTo:log)
                setup.standardOutput=output
                setup.standardError=output
                setup.terminationHandler={ [weak self] p in
                    try? output.close()
                    DispatchQueue.main.async {
                        guard let self=self,!self.closing else {return}
                        if p.terminationStatus != 0 {
                            self.fail("Setup failed. Check "+log.path+" and reopen to retry.")
                            return
                        }
                        do {
                            try Data().write(to:self.engine.appendingPathComponent("installed"))
                            try self.startEngine()
                        } catch {self.fail(error.localizedDescription)}
                    }
                }
                worker=setup
                try setup.run()
                return
            }
        }
        try startEngine()
    }

    private func startEngine() throws {
        let config=WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.mediaTypesRequiringUserActionForPlayback=[]
        let controller=config.userContentController
        controller.addScriptMessageHandler(self, contentWorld:.page, name:"lens")
        let api="""
        window.pywebview = {api:{
          invoke: (op,payload)=>window.webkit.messageHandlers.lens.postMessage({op,payload}),
          choose: purpose=>window.webkit.messageHandlers.lens.postMessage({op:'choose',purpose})
        }};
        """
        controller.addUserScript(WKUserScript(source:api,injectionTime:.atDocumentStart,forMainFrameOnly:true))
        view=WKWebView(frame:window.contentView!.bounds,configuration:config)
        view.autoresizingMask=[.width,.height]
        view.navigationDelegate=self
        view.uiDelegate=self
        window.contentView=view
        let p=Process(), output=Pipe()
        p.executableURL=interpreter
        p.arguments=["-B","-m","eventlens.pipe",home.appendingPathComponent("project").path]
        var env = environment
        env["EVENT_LENS_HOME"]=home.path
        env["PYTHONNOUSERSITE"]="1"
        env.removeValue(forKey:"PYTHONPATH")
        env.removeValue(forKey:"PYTHONHOME")
        p.environment=env
        p.currentDirectoryURL=engine
        p.standardInput=input
        p.standardOutput=output
        worker=p
        try p.run()
        DispatchQueue.global(qos:.userInitiated).async {
            var buffer=Data()
            while true {
                let chunk=output.fileHandleForReading.availableData
                if chunk.isEmpty { break }
                buffer.append(chunk)
                while let eol=buffer.firstIndex(of:10) {
                    let line=buffer.prefix(upTo:eol)
                    buffer.removeSubrange(...eol)
                    if let obj=try? JSONSerialization.jsonObject(with:line) as? [String:Any] {
                        DispatchQueue.main.async {self.receive(obj)}
                    }
                }
            }
            DispatchQueue.main.async { if !self.closing { self.fail("The video engine exited. Reopen Event Lens or rerun setup.") } }
        }
    }

    private func receive(_ obj:[String:Any]) {
        if let html=obj["page"] as? String {
            view.loadHTMLString(html,baseURL:nil)
        } else if let ident=obj["id"] as? Int {
            pending.removeValue(forKey:ident)?(obj["reply"],nil)
        }
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?,String?) -> Void) {
        guard !closing, message.frameInfo.isMainFrame, message.webView===view,
              let body=message.body as? [String:Any],let operation=body["op"] as? String else {
            replyHandler(nil,"Inactive desktop"); return
        }
        if operation=="choose" {
            choose(body["purpose"] as? String ?? "", replyHandler)
            return
        }
        guard let payload=body["payload"] as? String, payload.utf8.count<=12*1024*1024 else {
            replyHandler(nil,"Request too large");return
        }
        serial+=1
        let id=serial
        guard var line=try? JSONSerialization.data(withJSONObject:["id":id,"op":operation,"payload":payload]) else {
            replyHandler(nil,"Invalid request");return
        }
        line.append(10)
        pending[id]=replyHandler
        let data=line
        writes.async {
            do { try self.input.fileHandleForWriting.write(contentsOf:data) }
            catch { DispatchQueue.main.async { self.pending.removeValue(forKey:id)?(nil,"Engine closed") } }
        }
    }

    private func choose(_ purpose:String,_ answer:@escaping(Any?,String?)->Void) {
        if ["transfer","export"].contains(purpose) {
            let panel=NSSavePanel()
            panel.nameFieldStringValue = purpose=="transfer" ? "Project.eventlens" : "Evidence.mp4"
            panel.beginSheetModal(for:window){response in
                answer(response == .OK ? panel.url.map{[$0.path]} ?? [] : [],nil)
            }
        } else {
            let panel=NSOpenPanel()
            panel.allowsMultipleSelection=purpose=="index"
            panel.canChooseDirectories=false
            let videos=["mkv","webm","ogv","wmv","m4v","ts","flv","avi"].compactMap{ UTType(filenameExtension:$0) }
            panel.allowedContentTypes=purpose=="restore" ? [UTType(filenameExtension:"eventlens") ?? .data] : [.movie,.video,.audiovisualContent]+videos
            panel.beginSheetModal(for:window){response in
                answer(response == .OK ? panel.urls.map{$0.path}:[],nil)
            }
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy)->Void) {
        // Only the app's embedded document can access native dialogs or the pipe.
        let url=action.request.url?.absoluteString
        decisionHandler((url==nil || url=="about:blank") && action.targetFrame?.isMainFrame==true ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel=NSOpenPanel()
        panel.allowedContentTypes=[.image]
        panel.beginSheetModal(for:window){result in completionHandler(result == .OK ? panel.urls:nil)}
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard smokeFolder != nil else {return}
        verify(0,0)
    }

    private func savePreview(_ url:URL, completion:@escaping ()->Void) {
        // The test observes the generated document only, never the desktop.
        guard smokeFolder != nil else {return}
        view.takeSnapshot(with:nil) {image,error in
            guard let tiff=image?.tiffRepresentation,let bitmap=NSBitmapImageRep(data:tiff),
                  let png=bitmap.representation(using:.png,properties:[:]) else {
                self.fail(error?.localizedDescription ?? "Cannot render app image");return
            }
            do { try png.write(to:url); completion() }
            catch {self.fail(error.localizedDescription)}
        }
    }

    private func verify(_ step:Int,_ tries:Int) {
        guard let dir=smokeFolder else {return}
        if tries>300 {
            self.view.evaluateJavaScript("['toast','answer','reply','job','processor','stats'].map(id=>document.getElementById(id)?.innerText).join(' · ').slice(0,700)") { text,_ in
                self.fail("Desktop check timed out at step "+String(step)+" · "+String(describing:text))
            }
            return
        }
        let checks=[
            "document.querySelectorAll('#steps .step').length===2 && document.getElementById('processor').textContent.includes('5 models')",
            "document.querySelectorAll('#results .hit').length===1 && document.querySelectorAll('#citations button').length===2",
            "document.querySelectorAll('#results .hit').length===2 && document.querySelector('#player').videoWidth>0",
            "document.querySelector('#player').currentTime>0.5 && document.querySelectorAll('#reply .hit').length===4"
        ]
        view.evaluateJavaScript(checks[step]) {value,error in
            if let err=error {self.fail(err.localizedDescription);return}
            if value as? Bool != true {
                DispatchQueue.main.asyncAfter(deadline:.now()+0.5) {self.verify(step,tries+1)}
                return
            }
            if step==3 {
                self.view.evaluateJavaScript("document.querySelector('#player').pause()")
                self.savePreview(dir.appendingPathComponent("Event-Lens.png")) {
                    print("Desktop bundle opened, indexed, changed timing, played and cited the sample.")
                    NSApp.terminate(nil)
                }
                return
            }
            let actions=[
                "if (!document.getElementById('welcome').hidden) document.getElementById('demo').click()",
                "document.getElementById('max').value=5;document.getElementById('max').dispatchEvent(new Event('input'));document.getElementById('apply').click()",
                "document.getElementById('player').muted=true;document.getElementById('playRange').click();document.querySelector('[data-tab=answers]').click();document.getElementById('askForm').requestSubmit()"
            ]
            let advance: () -> Void = {
                self.view.evaluateJavaScript(actions[step]) { _,error in
                    if let error=error { self.fail(error.localizedDescription);return }
                    self.verify(step+1,0)
                }
            }
            if step == 0 || step == 2 {
                let url=dir.appendingPathComponent(step==0 ? "Welcome.png" : "Matches.png")
                DispatchQueue.main.asyncAfter(deadline:.now()+0.6) {self.savePreview(url,completion:advance)}
            } else {
                advance()
            }
        }
    }

    private func fail(_ reason:String){
        if smokeFolder != nil { fputs(reason+"\n",stderr); exit(1) }
        let alert=NSAlert()
        alert.messageText="Event Lens"
        alert.informativeText=reason
        alert.runModal()
        NSApp.terminate(nil)
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool{true}
    func applicationWillTerminate(_ notification:Notification) {
        closing=true
        for response in pending.values {response(nil,"Window closed")}
        pending.removeAll()
        try? input.fileHandleForWriting.close()
    }
}
let app=NSApplication.shared
let delegate=Desktop()
app.delegate=delegate
app.setActivationPolicy(.regular)
app.run()
