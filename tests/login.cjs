#!/usr/bin/env node
// Login UI regression checks. Uses the generated Demo snapshot and never
// contacts a bridge or Xiaomi account.
const assert = require("node:assert/strict")
const fs = require("node:fs")
const path = require("node:path")
const vm = require("node:vm")

const root = path.resolve(__dirname, "..")
const mainPath = path.join(root, "plugins/isle.mijia/main.js")
const mockPath = path.join(root, "_work/mock.json")
if (!fs.existsSync(mainPath)) throw new Error(`插件 main.js 不存在: ${mainPath}`)
if (!fs.existsSync(mockPath)) throw new Error(`Demo 快照不存在: ${mockPath}`)

const source = fs.readFileSync(mainPath, "utf8") +
  "\nglobalThis.__pluginTestApi = { refresh, action };\n"
const context = { console, Date, Math, Map, Set, Array, Object, String, Number, JSON }
vm.runInNewContext(source, context, { filename: mainPath })
const { refresh, action } = context.__pluginTestApi
const demo = JSON.parse(fs.readFileSync(mockPath, "utf8")).sources.default

function snapshot(overrides = {}) {
  const data = JSON.parse(demo.text)
  Object.assign(data, overrides)
  return { status: "ready", text: JSON.stringify(data) }
}

function hasHit(output, id) {
  return output.canvas.nodes.some((node) => node.hit?.action === id)
}

function textContains(output, value) {
  return output.canvas.nodes.some((node) => node.text?.includes(value))
}

function tap(input, id, now) {
  return action({ ...input, now, action: { id } })
}

function run(name, fn) {
  try {
    fn()
    process.stdout.write(`PASS ${name}\n`)
  } catch (error) {
    process.stderr.write(`FAIL ${name}: ${error.message}\n`)
    process.exitCode = 1
  }
}

const now = Date.now()
const login = snapshot({ state: "login", loginAvailable: true, message: "" })
const readyData = JSON.parse(demo.text)
readyData.loginAvailable = true
readyData.demo = false
readyData.at = Math.floor(now / 1000)
const ready = { status: "ready", text: JSON.stringify(readyData) }

run("桥接登录待扫码时显示步骤和扫码入口", () => {
  const out = refresh({ source: login, now })
  assert.ok(textContains(out, "扫码"))
  assert.ok(hasHit(out, "scanlogin"))
})

run("未配置、离线和已配对待登录页面显示桥接下载信息", () => {
  const states = [
    ["未配置", { status: "unconfigured", text: "" }],
    ["离线", { status: "offline", text: "" }],
    ["已配对待登录", login],
  ]

  for (const [name, source] of states) {
    const out = refresh({ source, now })
    assert.ok(textContains(out, "Mijia\\MijiaBridge.exe"), `${name}: 缺少桥接程序路径`)
    assert.ok(textContains(out, "github.com/ZoneSUN/isle-mijia-bridge"), `${name}: 缺少项目链接`)
  }
})

run("扫码入口从设置说明页发起登录请求", () => {
  let out = refresh({ source: ready, now })
  out = tap({ source: ready, storage: out.storage, settings: { free_mix: "false" } },
    "settings", now + 1)
  assert.ok(hasHit(out, "loginhelp"))
  out = tap({ source: ready, storage: out.storage, settings: { free_mix: "false" } },
    "loginhelp", now + 2)
  assert.ok(hasHit(out, "scanlogin"))
  out = tap({ source: ready, storage: out.storage }, "scanlogin", now + 3)
  assert.equal(out.request?.key, "control")
  assert.equal(out.request?.method, "POST")
  assert.deepEqual(JSON.parse(JSON.stringify(out.request?.body)), { op: "login" })
})

run("登录入口重复点击只发送一次", () => {
  const first = tap({ source: login, now }, "scanlogin", now + 1)
  assert.equal(first.request?.body?.op, "login")
  const second = tap({ source: login, storage: first.storage, now }, "scanlogin", now + 2)
  assert.equal(second.request, undefined)
})

run("未授权、离线、旧桥接和设备 pending 时不发送登录请求", () => {
  const unauthorized = { status: "unauthorized", text: "" }
  const offline = { status: "offline", text: "" }
  const legacyData = JSON.parse(JSON.stringify(readyData))
  legacyData.loginAvailable = false
  const legacy = { status: "ready", text: JSON.stringify(legacyData) }
  const pending = snapshot({ loginAvailable: true, receipt: { ref: "busy", state: "pending", message: "正在发送" } })

  for (const [name, source] of [
    ["unauthorized", unauthorized],
    ["offline", offline],
    ["legacy", legacy],
    ["device pending", pending],
  ]) {
    const out = tap({ source, now, storage: {view: "loginhelp"} }, "scanlogin", now + 1)
    assert.equal(out.request, undefined, name)
  }
})

run("202 仅表示登录请求已受理，登录态由后续 ready 快照给出", () => {
  const sent = tap({ source: login, now }, "scanlogin", now + 1)
  const accepted = action({ source: login, storage: sent.storage, now: now + 2,
    action: { id: "", lastWrite: { status: 202, body: { op: "login" } } } })
  assert.notEqual(accepted.status?.state, "ready")
  assert.ok(!textContains(accepted, "登录成功"))
  const loggedIn = refresh({ source: ready, storage: accepted.storage, now: now + 3 })
  assert.ok(hasHit(loggedIn, "dev_d0"))
  assert.equal(loggedIn.storage.view, "list")
})

if (process.exitCode) process.exit(process.exitCode)
process.stdout.write(`main.js: ${mainPath}\nmock: ${mockPath}\n`)
