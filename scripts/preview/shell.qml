// Renders hyprmoncfg Workspaces on a made-up desktop for the README and
// marketplace images, as someone with the whole family installed sees it.
// The widget and its service are the plugin's own, and beside them are the
// hyprmoncfg panel's bar widget and preview guard service, loaded from a
// checkout of crmne/omarchy-hyprmoncfg ("panel"), all as Omarchy's shell
// loads them. scripts/render-preview.py serves them a fictional desk: a
// fake Hyprland IPC with three displays and their workspaces, and a fake
// hyprmoncfg daemon with the workspace plan and the editor's state, both on
// private sockets, so nothing about this computer reaches the images. The
// desktop is a full-screen layer holding the theme's wallpaper and a
// stand-in for the Omarchy bar, with the widget where the stock workspaces
// sit and the panel's icon among the status icons.
//
// WORKSPACES_PREVIEW_SHOTS lists the shots:
//   desktop   the desktop, and separately the planner's card: the panel on
//             its Workspaces page, opened as a right-click on a number does
//   bar       the widget alone, planner closed
import QtQuick
import Quickshell
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "plugin" as Plugin
import "panel" as Hyprmoncfg

ShellRoot {
  id: shell

  readonly property string outDir: Quickshell.env("WORKSPACES_PREVIEW_OUT")
  readonly property string wallpaper: Quickshell.env("WORKSPACES_PREVIEW_WALLPAPER") || ""
  readonly property string screenName: Quickshell.env("WORKSPACES_PREVIEW_SCREEN") || ""
  readonly property var widgetSettings: JSON.parse(Quickshell.env("WORKSPACES_PREVIEW_SETTINGS") || "{}")
  readonly property var shots: String(Quickshell.env("WORKSPACES_PREVIEW_SHOTS") || "desktop").split(",")
  readonly property var targetScreen: {
    var screens = Quickshell.screens
    for (var i = 0; i < screens.length; i++) if (screens[i].name === shell.screenName) return screens[i]
    return screens.length ? screens[0] : null
  }

  // The plugins' services, which the bar hands to their widgets.
  Plugin.WorkspaceService { id: service }
  Hyprmoncfg.PreviewGuard { id: guard }

  // ---- Stand-in for the bar the widget sits in.
  QtObject {
    id: fakeBar
    property string position: "top"
    property bool vertical: false
    property int barSize: Style.bar.sizeHorizontal
    property var activePopout: null
    property var clickTargets: []
    property color barForeground: Commons.Color.foreground
    property color foreground: Commons.Color.foreground
    property color background: Commons.Color.background
    property color urgent: Commons.Color.urgent
    property bool foregroundAnimationEnabled: false
    property bool transparent: false
    property string fontFamily: Style.font.family
    property var shell: QtObject {
      property var barConfig: null
      property var pluginRegistry: null
      function serviceFor(id) { return id === "crmne.hyprmoncfg" ? guard : service }
      function updateEntryInline(id, entry) { return true }
    }
    function run(command) {}
    function moduleWidgets(id) { return [widget] }
    function requestPopout(key) { activePopout = key }
    function releasePopout(key) { if (activePopout === key) activePopout = null }
    function targetBelongsToWindow(target, window) { return false }
    function switchPanelFrom(item, direction) { return false }
    function setCenterHoverRevealSuppressed(value) {}
    function registerClickTarget(item) {}
    function unregisterClickTarget(item) {}
    function showTooltip(item, text) {}
    function hideTooltip(item) {}
  }

  // A glyph in the bar, drawn the way Omarchy's status icons are.
  component BarGlyph: Text {
    width: Style.bar.iconSlot
    height: fakeBar.barSize
    horizontalAlignment: Text.AlignHCenter
    verticalAlignment: Text.AlignVCenter
    color: Commons.Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.bar.iconFont
  }

  // The desktop: the theme's wallpaper under a bar laid out like Omarchy's
  // default one, with the widget in the workspaces' place. It never takes
  // the keyboard.
  PanelWindow {
    id: desktop
    screen: shell.targetScreen
    anchors { top: true; left: true; right: true; bottom: true }
    exclusionMode: ExclusionMode.Ignore
    color: Commons.Color.background
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.namespace: "workspaces-preview"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None

    Item {
      id: desktopContent
      anchors.fill: parent

      Image {
        anchors.fill: parent
        source: shell.wallpaper ? "file://" + shell.wallpaper : ""
        fillMode: Image.PreserveAspectCrop
        asynchronous: false
        smooth: true
        mipmap: true
      }

      Rectangle {
        id: barStrip
        anchors { top: parent.top; left: parent.left; right: parent.right }
        height: fakeBar.barSize
        color: Commons.Color.background

        Row {
          anchors { left: parent.left; leftMargin: Style.space(4); top: parent.top; bottom: parent.bottom }
          BarGlyph { text: "\ue900"; font.family: "omarchy" }
          Plugin.Workspaces {
            id: widget
            height: parent.height
            bar: fakeBar
            settings: shell.widgetSettings
            // A right-click asks the panel's service for its Workspaces page.
            // The shell routes it there over IPC (omarchy-shell
            // crmne.hyprmoncfg.editor workspaces ORIGIN); this is that call.
            plannerLauncher: function(origin) {
              widget.finishPlannerOpen(guard.openWorkspacePage(JSON.stringify(origin)) === "ok")
            }
          }
        }

        Text {
          anchors.centerIn: parent
          text: "Tuesday 14:32"
          color: Commons.Color.foreground
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }

        Row {
          // Placed from the screen's width rather than anchored to the strip,
          // so the panel's icon is already where it ends up when the panel
          // loads: the planner's anchor measures the icon's place only then.
          x: (shell.targetScreen ? shell.targetScreen.width : parent.width) - Style.space(4) - implicitWidth
          anchors { top: parent.top; bottom: parent.bottom }
          Hyprmoncfg.BarWidget {
            id: panelWidget
            height: parent.height
            bar: fakeBar
            moduleName: "crmne.hyprmoncfg"
            settings: ({ showBarIcon: true })
          }
          BarGlyph { text: "󰂯" }
          BarGlyph { text: "󰕾" }
          BarGlyph { text: "󰈀" }
        }
      }
    }
  }

  function findByProperty(item, name) {
    if (!item) return null
    if (item[name] !== undefined && item.hasOwnProperty && item.hasOwnProperty(name)) return item
    var kids = item.data || item.children || []
    for (var i = 0; i < kids.length; i++) {
      var found = findByProperty(kids[i], name)
      if (found) return found
    }
    return null
  }

  // The panel the planner opens, and the visible card inside its layer.
  function panelItem() { return shell.findByProperty(panelWidget, "activePage") }
  function cardItem() {
    var surface = shell.findByProperty(panelWidget, "cardOrigin")
    var card = surface ? surface.contentItem[0] : null
    while (card && card.borderSpec === undefined) card = card.parent
    return card
  }

  // Grabs come out at the window's device scale, so as sharp as the screen.
  function grab(item, name, next) {
    item.grabToImage(function(result) {
      result.saveToFile(shell.outDir + "/" + name + ".png")
      next()
    })
  }

  // The widget is ready once the plan has arrived and every display has
  // its workspaces; the planner once the editor's state has.
  function ready(kind) {
    var panel = shell.panelItem()
    return service.ready && widget.planAvailable && widget.groups.length === 3
      && (kind === "bar" || (!!panel && panel.opened && panel.backendConnected && panel.editorReady))
  }

  property int shot: -1
  property int waits: 0
  property string lastSize: ""
  function nextShot() {
    shot++
    waits = 0
    lastSize = ""
    if (shot >= shots.length) { panelWidget.close(); Qt.quit(); return }
    panelWidget.close()
    settle.start()
  }
  function capture() {
    var kind = shots[shot]
    if (++waits > 30) { console.log("WORKSPACES-PREVIEW-TIMEOUT " + kind); Qt.quit(); return }
    var panel = shell.panelItem()
    // Right-click the focused display's group, as a person would.
    if (kind === "desktop" && panel && !panel.opened) widget.toggleOverview("")
    if (!shell.ready(kind)) { settle.start(); return }
    if (kind === "bar") {
      shell.grab(widget, "bar", shell.nextShot)
      return
    }
    if (!panel.workspaceOnly || panel.activePage !== "workspaces") { console.log("WORKSPACES-PREVIEW-WRONG-PAGE " + panel.activePage); Qt.quit(); return }
    var card = shell.cardItem()
    var size = card ? Math.round(card.width) + "x" + Math.round(card.height) : ""
    if (!card || card.height < 100 || size !== lastSize) { lastSize = size; settle.start(); return }
    if (panel.lastError) console.log("WORKSPACES-PREVIEW-ERROR " + panel.lastError)
    var origin = desktopContent.mapToGlobal(0, 0)
    var g = card.mapToGlobal(0, 0)
    console.log("WORKSPACES-GEOMETRY " + JSON.stringify({
      name: kind, card: { x: g.x - origin.x, y: g.y - origin.y, width: card.width, height: card.height },
      desktop: { width: desktop.width, height: desktop.height }, bar: { height: barStrip.height }
    }))
    shell.grab(desktopContent, kind, function() { shell.grab(card, kind + "-card", shell.nextShot) })
  }

  Timer { id: settle; interval: 700; onTriggered: shell.capture() }
  Timer { interval: 1500; running: true; onTriggered: shell.nextShot() }
}
