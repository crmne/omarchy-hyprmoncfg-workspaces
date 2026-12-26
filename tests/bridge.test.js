// Replacement bars give widgets no serviceFor, so the widget reads the service
// from Bridge.js. tests/bridge.rb runs the real service and lookup.
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

const read = name => fs.readFileSync(path.join(__dirname, '..', name), 'utf8')

test('a retired service does not clear its hot-reloaded replacement', () => {
  const Bridge = vm.createContext({})
  vm.runInContext(read('Bridge.js').replace(/^\.pragma.*$/m, ''), Bridge)
  const old = {}, next = {}
  Bridge.publish(old)
  Bridge.publish(next)
  Bridge.clear(old)
  assert.equal(Bridge.current(), next)
  Bridge.clear(next)
  assert.equal(Bridge.current(), null)
})

test('the service publishes itself and the widget looks it up', () => {
  const service = read('WorkspaceService.qml')
  assert.match(service, /onCompleted: Bridge\.publish\(root\)/)
  assert.match(service, /onDestruction: Bridge\.clear\(root\)/)
  assert.match(read('Workspaces.qml'), /readonly property var service: serviceLookup\.service/)
})
