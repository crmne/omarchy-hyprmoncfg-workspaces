import QtQuick
import "Bridge.js" as Bridge

// Finds this plugin's service. Omarchy's own bar hands it out through
// serviceFor. A replacement or cloned bar gives widgets a shell that answers
// null, so there the service is the one it published in Bridge.js.
QtObject {
  id: root

  property var shell: null
  property string moduleName: ""

  readonly property var direct: root.shell && typeof root.shell.serviceFor === "function"
    ? root.shell.serviceFor(root.moduleName) : null
  property var published: null
  readonly property var service: root.direct || root.published

  // Assigned only when it changes, so the bar does not re-evaluate every second.
  readonly property Timer search: Timer {
    interval: 1000
    running: !root.direct
    repeat: true
    triggeredOnStart: true
    onTriggered: {
      var current = Bridge.current()
      if (current !== root.published) root.published = current
    }
  }
}
