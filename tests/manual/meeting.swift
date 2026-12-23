import AppKit
import Foundation

final class Study: NSObject, NSApplicationDelegate, NSTextViewDelegate, NSWindowDelegate {
  let window = NSWindow(
    contentRect: NSRect(x: 0, y: 0, width: 960, height: 560),
    styleMask: [.titled, .closable, .resizable, .miniaturizable], backing: .buffered, defer: false)
  let field = NSTextView(frame: NSRect(x: 55, y: 205, width: 846, height: 150))
  let box = NSButton(checkboxWithTitle: "Include agenda", target: nil, action: nil)
  let info = NSTextField(labelWithString: "")
  func log(_ event: String) {
    print(String(format: "%.3f", Date().timeIntervalSince1970), event)
    fflush(stdout)
  }
  func label(_ txt: String, _ size: CGFloat, _ y: CGFloat, _ strong: Bool = false) {
    let label = NSTextField(labelWithString: txt)
    label.frame = NSRect(x: 55, y: y, width: 856, height: size * 1.7)
    label.font = NSFont.systemFont(ofSize: size, weight: strong ? .semibold : .regular)
    window.contentView?.addSubview(label)
  }
  func applicationDidFinishLaunching(_ notification: Notification) {
    let menu = NSMenu()
    let edit = NSMenu(title: "Edit")
    menu.addItem(withTitle: "Meeting Sample", action: nil, keyEquivalent: "").submenu = NSMenu()
    menu.addItem(withTitle: "Edit", action: nil, keyEquivalent: "").submenu = edit
    for (title, key, action) in [
      ("Undo", "z", "undo:"), ("Cut", "x", "cut:"), ("Copy", "c", "copy:"),
      ("Paste", "v", "paste:"), ("Select All", "a", "selectAll:"),
    ] {
      edit.addItem(withTitle: title, action: Selector(action), keyEquivalent: key)
    }
    NSApp.mainMenu = menu
    window.title = "Meeting draft"
    window.delegate = self
    window.minSize = NSSize(width: 960, height: 560)
    window.center()
    label("Meeting draft", 33, 453, true)
    label("Local test only. Nothing here can be sent.", 17, 423)
    label("Message", 17, 370, true)
    field.isEditable = true
    field.allowsUndo = true
    field.isRichText = false
    field.font = NSFont.systemFont(ofSize: 24)
    field.drawsBackground = true
    field.textContainerInset = NSSize(width: 14, height: 14)
    field.setAccessibilityLabel("Message")
    field.delegate = self
    field.isAutomaticTextReplacementEnabled = false
    field.isAutomaticSpellingCorrectionEnabled = false
    window.contentView?.addSubview(field)
    box.frame = NSRect(x: 55, y: 129, width: 310, height: 54)
    box.font = NSFont.systemFont(ofSize: 21)
    box.target = self
    box.action = #selector(change)
    window.contentView?.addSubview(box)
    info.frame = NSRect(x: 55, y: 49, width: 725, height: 37)
    info.font = NSFont.systemFont(ofSize: 16)
    info.textColor = NSColor.secondaryLabelColor
    window.contentView?.addSubview(info)
    let reset = NSButton(title: "Reset sample", target: self, action: #selector(resetSample))
    reset.frame = NSRect(x: 782, y: 54, width: 126, height: 36)
    window.contentView?.addSubview(reset)
    window.makeKeyAndOrderFront(nil)
    window.makeFirstResponder(field)
    log("ready")
    update()
  }
  @objc func resetSample() {
    field.string = ""
    box.state = .off
    window.makeFirstResponder(field)
    log("reset")
    update()
  }
  @objc func change() {
    log("checkbox " + (box.state == .on ? "on" : "off"))
    update()
  }
  func update() {
    info.stringValue =
      String(field.string.count) + " characters   ·   Agenda "
      + (box.state == .on ? "included" : "off")
  }
  func textDidChange(_ notification: Notification) {
    let t = field.string.lowercased()
    log(
      "chars=\(t.count) has3=\(t.contains("3") || t.contains("three")) has4=\(t.contains("4") || t.contains("four"))"
    )
    update()
  }
  func windowWillClose(_ notification: Notification) { NSApp.terminate(nil) }
}
let app = NSApplication.shared
let study = Study()
app.setActivationPolicy(.regular)
app.delegate = study
app.run()
