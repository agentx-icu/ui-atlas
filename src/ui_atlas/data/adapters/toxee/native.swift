import AppKit
import ApplicationServices
import Foundation
import ScreenCaptureKit
import Vision

struct NativeError: Error, CustomStringConvertible {
    let description: String
    init(_ description: String) { self.description = description }
}

func attribute<T>(_ object: AXUIElement, _ key: String, as type: T.Type) -> T? {
    var result: CFTypeRef?
    guard AXUIElementCopyAttributeValue(object, key as CFString, &result) == .success else {
        return nil
    }
    return result as? T
}

func windowTarget(_ target: String) throws -> (NSRunningApplication, AXUIElement) {
    guard AXIsProcessTrusted(), CGPreflightPostEventAccess(), CGPreflightScreenCaptureAccess() else {
        throw NativeError("native capture requires Accessibility and Screen Recording permissions for the launching app")
    }
    let app: NSRunningApplication?
    if let pid = Int32(target) {
        app = NSRunningApplication(processIdentifier: pid)
    } else {
        app = NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.iphonesimulator").first
    }
    guard let app else { throw NativeError("target application is absent") }
    let ax = AXUIElementCreateApplication(app.processIdentifier)
    let windows = attribute(ax, kAXWindowsAttribute, as: [AXUIElement].self) ?? []
    let window = windows.first { candidate in
        let title = attribute(candidate, kAXTitleAttribute, as: String.self) ?? ""
        if Int32(target) != nil { return !title.isEmpty }
        return title == target || title.hasPrefix(target + " – ")
    }
    guard let window else { throw NativeError("owned target window did not appear") }
    return (app, window)
}

func frame(_ window: AXUIElement) throws -> CGRect {
    guard let location = attribute(window, kAXPositionAttribute, as: AXValue.self),
          let extent = attribute(window, kAXSizeAttribute, as: AXValue.self) else {
        throw NativeError("could not read target window bounds")
    }
    var origin = CGPoint.zero
    var size = CGSize.zero
    guard AXValueGetValue(location, .cgPoint, &origin), AXValueGetValue(extent, .cgSize, &size),
          size.width > 0, size.height > 0 else { throw NativeError("target window has invalid bounds") }
    return CGRect(origin: origin, size: size)
}

func raise(_ app: NSRunningApplication, _ window: AXUIElement) throws {
    AXUIElementSetAttributeValue(AXUIElementCreateApplication(app.processIdentifier),
                                 kAXFrontmostAttribute as CFString, kCFBooleanTrue)
    AXUIElementPerformAction(window, kAXRaiseAction as CFString)
    app.activate()
    for _ in 0..<20 {
        if NSWorkspace.shared.frontmostApplication?.processIdentifier == app.processIdentifier { return }
        Thread.sleep(forTimeInterval: 0.05)
    }
    throw NativeError("could not activate owned target window")
}

func simulatorViewport(_ window: AXUIElement) throws -> CGRect {
    let children = attribute(window, kAXChildrenAttribute, as: [AXUIElement].self) ?? []
    guard let content = children.first(where: {
        attribute($0, kAXRoleAttribute, as: String.self) == kAXGroupRole
    }) else { throw NativeError("could not find the owned simulator's screen") }
    return try frame(content)
}

func putOnScreen(_ window: AXUIElement) throws {
    let bounds = try frame(window)
    let display = CGDisplayBounds(CGMainDisplayID())
    guard !display.insetBy(dx: 12, dy: 32).contains(bounds),
          bounds.width < display.width, bounds.height < display.height - 35 else { return }
    var point = CGPoint(x: display.midX - bounds.width / 2,
                        y: display.minY + max(30, (display.height - bounds.height) / 2))
    if let value = AXValueCreate(.cgPoint, &point) {
        AXUIElementSetAttributeValue(window, kAXPositionAttribute as CFString, value)
    }
}

func hasSheet(_ window: AXUIElement) -> Bool {
    let children = attribute(window, kAXChildrenAttribute, as: [AXUIElement].self) ?? []
    return children.contains {
        attribute($0, kAXRoleAttribute, as: String.self) == kAXSheetRole
    }
}

func sheetContains(_ window: AXUIElement, text: String) -> Bool {
    let children = attribute(window, kAXChildrenAttribute, as: [AXUIElement].self) ?? []
    let sheets = children.filter {
        attribute($0, kAXRoleAttribute, as: String.self) == kAXSheetRole
    }
    var queue = sheets
    var scanned = 0
    while let item = queue.popLast(), scanned < 250 {
        scanned += 1
        for key in [kAXTitleAttribute, kAXValueAttribute, kAXDescriptionAttribute] {
            if let value = attribute(item, key, as: String.self), value == text {
                return true
            }
        }
        queue.append(contentsOf: attribute(item, kAXChildrenAttribute, as: [AXUIElement].self) ?? [])
    }
    return false
}

func click(_ point: CGPoint, pid: pid_t) {
    guard NSWorkspace.shared.frontmostApplication?.processIdentifier == pid else { return }
    CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left)?.post(tap: .cghidEventTap)
    CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: point, mouseButton: .left)?.post(tap: .cghidEventTap)
    Thread.sleep(forTimeInterval: 0.09)
    CGEvent(mouseEventSource: nil, mouseType: .leftMouseUp, mouseCursorPosition: point, mouseButton: .left)?.post(tap: .cghidEventTap)
}

func key(_ code: CGKeyCode, pid: pid_t, flags: CGEventFlags = [], text: String? = nil) {
    guard NSWorkspace.shared.frontmostApplication?.processIdentifier == pid else { return }
    for down in [true, false] {
        guard let event = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: down) else { continue }
        event.flags = flags
        if let text {
            let utf16 = Array(text.utf16)
            event.keyboardSetUnicodeString(stringLength: utf16.count, unicodeString: utf16)
        }
        event.post(tap: .cghidEventTap)
    }
}

func recognize(_ file: String) throws {
    let request = VNRecognizeTextRequest()
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    try VNImageRequestHandler(url: URL(fileURLWithPath: file)).perform([request])
    let observations: [[String: Any]] = (request.results ?? []).compactMap { result in
        guard let text = result.topCandidates(1).first, text.confidence >= 0.33 else { return nil }
        return ["label": text.string, "x": result.boundingBox.midX, "y": 1 - result.boundingBox.midY]
    }
    print(String(decoding: try JSONSerialization.data(withJSONObject: observations), as: UTF8.self))
}

func ownedWindowID(_ app: NSRunningApplication, bounds: CGRect) throws -> CGWindowID {
    let windows = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
        as? [[String: Any]] ?? []
    let matches = windows.filter { item in
        guard item[kCGWindowOwnerPID as String] as? Int32 == app.processIdentifier,
              item[kCGWindowLayer as String] as? Int == 0,
              let frame = item[kCGWindowBounds as String] as? [String: Any] else { return false }
        return CGRect(dictionaryRepresentation: frame as CFDictionary) == bounds
    }
    guard matches.count == 1, let id = matches[0][kCGWindowNumber as String] as? CGWindowID else {
        throw NativeError("could not uniquely match the owned window ID")
    }
    return id
}

@available(macOS 14.2, *)
func captureWindowAndSheet(_ id: CGWindowID, pid: pid_t, bounds: CGRect, destination: String) async throws {
    let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
    guard let window = content.windows.first(where: {
        $0.windowID == id && $0.owningApplication?.processID == pid && $0.frame == bounds
    }), let display = content.displays.first(where: { $0.frame.contains(bounds) }) else {
        throw NativeError("the owned window is no longer on a single display at the verified bounds")
    }
    let filter = SCContentFilter(display: display, including: [window])
    let configuration = SCStreamConfiguration()
    configuration.sourceRect = bounds.offsetBy(dx: -display.frame.minX, dy: -display.frame.minY)
    configuration.width = Int((bounds.width * CGFloat(filter.pointPixelScale)).rounded(.up))
    configuration.height = Int((bounds.height * CGFloat(filter.pointPixelScale)).rounded(.up))
    configuration.showsCursor = false
    configuration.ignoreShadowsDisplay = true
    configuration.includeChildWindows = true
    let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: configuration)
    guard let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]) else {
        throw NativeError("could not encode the owned window as PNG")
    }
    try png.write(to: URL(fileURLWithPath: destination), options: .atomic)
}

func main() async throws {
    let args = Array(CommandLine.arguments.dropFirst())
    guard args.count >= 2 else { throw NativeError("native helper needs a command and target") }
    if args[0] == "ocr" {
        try recognize(args[1])
        return
    }
    let (app, window) = try windowTarget(args[1])
    try raise(app, window)
    let desktop = Int32(args[1]) != nil
    try putOnScreen(window)
    let bounds = desktop ? try frame(window) : try simulatorViewport(window)
    switch args[0] {
    case "bounds":
        let result = [bounds.minX, bounds.minY, bounds.width, bounds.height].map { Int($0.rounded()) }
        print(String(decoding: try JSONSerialization.data(withJSONObject: result), as: UTF8.self))
    case "sheet":
        print(hasSheet(window) ? "present" : "absent")
    case "sheet-value":
        guard args.count == 3 else { throw NativeError("missing sheet value") }
        print(sheetContains(window, text: args[2]) ? "present" : "absent")
    case "window-id":
        print(try ownedWindowID(app, bounds: bounds))
    case "capture-window":
        guard desktop, args.count == 4, let expected = CGWindowID(args[2]),
              try ownedWindowID(app, bounds: bounds) == expected, hasSheet(window) else {
            throw NativeError("the verified window and attached sheet are no longer available")
        }
        if #available(macOS 14.2, *) {
            try await captureWindowAndSheet(expected, pid: app.processIdentifier, bounds: bounds, destination: args[3])
        } else {
            let capture = Process()
            capture.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
            capture.arguments = ["-x", "-l\(expected)", "-o", args[3]]
            try capture.run()
            capture.waitUntilExit()
            guard capture.terminationStatus == 0 else { throw NativeError("owned window capture failed") }
        }
        guard hasSheet(window), try frame(window) == bounds,
              try ownedWindowID(app, bounds: bounds) == expected else {
            throw NativeError("the owned window or sheet changed during capture")
        }
    case "click":
        guard args.count == 4, let x = Double(args[2]), let y = Double(args[3]),
              (0...1).contains(x), (0...1).contains(y) else { throw NativeError("invalid window-relative click") }
        click(CGPoint(x: bounds.minX + x * bounds.width, y: bounds.minY + y * bounds.height), pid: app.processIdentifier)
    case "dismiss-sheet":
        guard !desktop else { throw NativeError("sheet drag is only supported in the simulator") }
        let start = CGPoint(x: bounds.midX, y: bounds.minY + 0.10 * bounds.height)
        CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: start, mouseButton: .left)?.post(tap: .cghidEventTap)
        CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: start, mouseButton: .left)?.post(tap: .cghidEventTap)
        for index in 1...16 {
            let location = CGPoint(x: start.x, y: start.y + CGFloat(index) / 16 * 0.60 * bounds.height)
            CGEvent(mouseEventSource: nil, mouseType: .leftMouseDragged, mouseCursorPosition: location, mouseButton: .left)?.post(tap: .cghidEventTap)
            try await Task.sleep(nanoseconds: 17_000_000)
        }
        let end = CGPoint(x: start.x, y: start.y + 0.60 * bounds.height)
        CGEvent(mouseEventSource: nil, mouseType: .leftMouseUp, mouseCursorPosition: end, mouseButton: .left)?.post(tap: .cghidEventTap)
    case "folder":
        guard args.count == 3, args[2].hasPrefix("/"), Int32(args[1]) != nil else { throw NativeError("invalid destination") }
        key(5, pid: app.processIdentifier, flags: [.maskCommand, .maskShift])
        try await Task.sleep(nanoseconds: 700_000_000)
        let systemWide = AXUIElementCreateSystemWide()
        guard let field = attribute(systemWide, kAXFocusedUIElementAttribute, as: AXUIElement.self),
              attribute(field, kAXRoleAttribute, as: String.self) == kAXTextFieldRole else {
            throw NativeError("Go to Folder did not expose a focused path field")
        }
        key(0, pid: app.processIdentifier, text: args[2])
        try await Task.sleep(nanoseconds: 850_000_000)
        key(36, pid: app.processIdentifier)
    default: throw NativeError("unknown native command")
    }
}

do {
    try await main()
} catch {
    fputs("\(error)\n", stderr)
    exit(1)
}
