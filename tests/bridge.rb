#!/usr/bin/env ruby
# Replacement and cloned bars give widgets a shell whose serviceFor answers
# null (Omarchy's pluginShellForBarEntry). The production lookup must still
# find the production service there, with the plan a fake daemon sent it.
require 'fileutils'
require 'json'
require 'open3'
require 'socket'
require 'tmpdir'

root = File.expand_path('..', __dir__)
cache = File.join(Dir.home, '.cache', 'hmw-bridge')
FileUtils.mkdir_p(cache)
Dir.mktmpdir('b-', cache) do |stage|
  runtime = File.join(stage, 'rt')
  FileUtils.mkdir_p(runtime, mode: 0o700)
  %w[WorkspaceService.qml ServiceLookup.qml Bridge.js].each { |name| FileUtils.cp(File.join(root, name), stage) }
  File.write(File.join(stage, 'shell.qml'), <<~QML)
    import QtQuick
    import Quickshell
    ShellRoot {
      id: root
      property var first: null
      property var second: null
      property int step: 0
      property int ticks: 0
      Component { id: serviceComponent; WorkspaceService {} }
      QtObject { id: replacementShell; function serviceFor(id) { return null } }
      QtObject { id: omarchyShell; function serviceFor(id) { return id === "crmne.hyprmoncfg-workspaces" ? direct : null } }
      QtObject { id: direct }
      ServiceLookup { id: replacement; shell: replacementShell; moduleName: "crmne.hyprmoncfg-workspaces" }
      ServiceLookup { id: stock; shell: omarchyShell; moduleName: "crmne.hyprmoncfg-workspaces" }
      Component.onCompleted: first = serviceComponent.createObject(root)
      function planned(service) {
        return service && service.ready && service.document.workspace_plan.length === 1
      }
      Timer {
        interval: 50; repeat: true; running: true
        onTriggered: {
          root.ticks++
          if (stock.service !== direct) { console.log("BRIDGE_FAIL: Omarchy's own bar lost its service"); Qt.quit() }
          if (root.step === 0 && replacement.service === root.first && root.planned(root.first)) {
            // A hot reload starts the new service before the old one goes.
            root.second = serviceComponent.createObject(root)
            root.first.destroy()
            root.step = 1
          } else if (root.step === 1 && replacement.service === root.second && root.planned(root.second)) {
            root.second.destroy()
            root.step = 2
          } else if (root.step === 2 && !replacement.service) {
            console.log("BRIDGE_PASS"); Qt.quit()
          } else if (root.ticks > 200) {
            console.log("BRIDGE_FAIL: the widget's service is " + replacement.service + " at step " + root.step); Qt.quit()
          }
        }
      }
    }
  QML
  server = UNIXServer.new(File.join(runtime, 'hyprmoncfgd.sock'))
  peer = Thread.new do
    loop do
      socket = server.accept
      Thread.new do
        request = JSON.parse(socket.gets)
        socket.puts(JSON.generate(type: 'response', protocol_version: 1, id: request['id'],
          result: {schema_version: 1, monitors: [], workspace_plan: [{output_name: 'DP-1', workspaces: ['1', '2']}]}))
        socket.gets
      end
    end
  rescue IOError
    nil
  end
  output, result = Open3.capture2e(
    {'XDG_RUNTIME_DIR' => runtime, 'QT_QPA_PLATFORM' => 'offscreen',
     'QT_QPA_PLATFORMTHEME' => 'basic', 'QT_QUICK_BACKEND' => 'software',
     'QS_DISABLE_CRASH_HANDLER' => '1'},
    'timeout', '30s', 'quickshell', '-p', stage, '--no-color', rlimit_core: 0)
  server.close
  peer.join(2)
  unless result.success? && output.include?('BRIDGE_PASS') && !output.include?('BRIDGE_FAIL')
    warn output
    abort 'Workspace bridge test failed'
  end
  puts 'PASS: a widget on a replacement bar finds the service, its plan, and a hot-reloaded replacement'
end
Dir.rmdir(cache) if Dir.empty?(cache)
