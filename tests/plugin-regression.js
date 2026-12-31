#!/usr/bin/env node
// Synthetic UI regression checks. This script never contacts a bridge or device.
const assert = require("node:assert/strict")
const fs = require("node:fs")
const path = require("node:path")
const vm = require("node:vm")

const defaultMain = path.resolve(__dirname, "../../mijia-pr/plugins/isle.mijia/main.js")
const mainPath = process.argv[2] ? path.resolve(process.argv[2]) : defaultMain
if (!fs.existsSync(mainPath)) throw new Error(`插件 main.js 不存在: ${mainPath}`)
const source = fs.readFileSync(mainPath, "utf8") +
  "\nglobalThis.__pluginTestApi = { refresh, action };\n"
const context = { console, Date, Math, Map, Set, Array, Object, String, Number, JSON }
vm.runInNewContext(source, context, { filename: mainPath })
const { refresh, action } = context.__pluginTestApi

function snapshot(overrides = {}) {
  const schemas = {
    lamp: [{ id: "on", key: "on", label: "电源", type: "bool", read: true, write: true,
      requiresConfirm: false }],
    heater: [{ id: "heat", key: "target-temperature", label: "目标温度", type: "number",
      bounds: [5, 35, 1], read: true, write: true, requiresConfirm: true }],
  }
  const data = {
    state: "ready", account: "synthetic", demo: false, at: 1700000000,
    complete: true, snapshotId: "snapshot-old", homes: [{ id: "h1", name: "测试家庭" }],
    scenes: [{ id: "scene-1", home: "h1", name: "睡眠场景" }], schemas,
    devices: [
      { id: "lamp-1", home: "h1", name: "客厅灯", room: "客厅", kind: "灯光", online: true,
        schema: "lamp", values: [false], watts: 8, day: 0.2, month: 2 },
      { id: "heater-1", home: "h1", name: "暖气", room: "客厅", kind: "暖气", online: true,
        schema: "heater", values: [20], watts: 1200, day: 5, month: 30 },
    ],
    ...overrides,
  }
  return { status: "ready", text: JSON.stringify(data) }
}

function hit(output, id) {
  return output.canvas.nodes.some((node) => node.hit?.action === id)
}
function tap(input, id, now) {
  return action({ ...input, now, action: { id } })
}
function copy(value) {
  return JSON.parse(JSON.stringify(value))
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

const baseNow = 1700000000000
run("点击先生成请求，成功由 202 写回事件确认", () => {
  let out = refresh({ source: snapshot(), now: baseNow })
  assert.equal(hit(out, "on_lamp-1"), true)
  out = tap({ source: snapshot(), storage: out.storage }, "on_lamp-1", baseNow + 1)
  assert.equal(out.request?.method, "POST")
  assert.equal(out.request?.body?.op, "set")
  assert.equal(out.request?.body?.id, "lamp-1")
  assert.equal(out.request?.body?.value, true)
  const sameFrame = tap({ source: snapshot(), storage: out.storage }, "on_lamp-1", baseNow + 2)
  assert.equal(sameFrame.request, undefined)
  const accepted = action({ source: snapshot(), storage: out.storage, now: baseNow + 2,
    action: { id: "", lastWrite: { status: 202, body: { ref: "r1" } } } })
  assert.equal(accepted.storage.pending.ref, "r1")
  const duplicate = tap({ source: snapshot(), storage: accepted.storage }, "on_lamp-1", baseNow + 3)
  assert.equal(duplicate.request, undefined)
})

run("超过有效期的旧快照停止控制", () => {
  const old = snapshot({ at: Math.floor(baseNow / 1000) - 100, snapshotId: "snapshot-old" })
  const out = refresh({ source: old, now: baseNow })
  assert.equal(hit(out, "on_lamp-1"), false)
  const attempted = tap({ source: old, storage: out.storage }, "on_lamp-1", baseNow + 1)
  assert.equal(attempted.request, undefined)
})

run("confirmed 且新值匹配后撤销乐观 pending", () => {
  const prior = refresh({ source: snapshot(), now: baseNow })
  const sent = tap({ source: snapshot(), storage: prior.storage }, "on_lamp-1", baseNow + 1)
  const accepted = action({ source: snapshot(), storage: sent.storage, now: baseNow + 2,
    action: { id: "", lastWrite: { status: 202, body: { ref: "r1" } } } })
  const changed = snapshot({ snapshotId: "snapshot-new", devices: [
    { id: "lamp-1", home: "h1", name: "客厅灯", room: "客厅", kind: "灯光", online: true,
      schema: "lamp", values: [true], watts: 8, day: 0.2, month: 2 },
    { id: "heater-1", home: "h1", name: "暖气", room: "客厅", kind: "暖气", online: true,
      schema: "heater", values: [20], watts: 1200, day: 5, month: 30 },
  ], receipt: { ref: "r1", state: "confirmed", snapshotId: "snapshot-new" } })
  const checked = refresh({ source: changed, storage: accepted.storage, now: baseNow + 3 })
  assert.equal(checked.storage.pending, undefined)
  assert.ok(checked.pinned)
})

run("202 后旧快照不能重复点击", () => {
  const initial = refresh({ source: snapshot(), now: baseNow })
  const sent = tap({ source: snapshot(), storage: initial.storage }, "on_lamp-1", baseNow + 1)
  const accepted = action({ source: snapshot(), storage: sent.storage, now: baseNow + 2,
    action: { id: "", lastWrite: { status: 202, body: { ref: "old-r" } } } })
  const locked = refresh({ source: snapshot(), storage: accepted.storage, now: baseNow + 3 })
  assert.equal(hit(locked, "on_lamp-1"), false)
  assert.ok(locked.storage.pending)
})

run("confirmed 旧快照或新快照值不匹配时继续锁定", () => {
  const initial = refresh({ source: snapshot(), now: baseNow })
  const sent = tap({ source: snapshot(), storage: initial.storage }, "on_lamp-1", baseNow + 1)
  const accepted = action({ source: snapshot(), storage: sent.storage, now: baseNow + 2,
    action: { id: "", lastWrite: { status: 202, body: { ref: "r3" } } } })
  const old = refresh({ source: snapshot({ receipt: { ref: "r3", state: "confirmed" } }),
    storage: accepted.storage, now: baseNow + 3 })
  assert.ok(old.storage.pending)
  const mismatch = refresh({ source: snapshot({ snapshotId: "snapshot-new",
    receipt: { ref: "r3", state: "confirmed" } }), storage: accepted.storage, now: baseNow + 4 })
  assert.ok(mismatch.storage.pending)
})

run("error 回执和超时清理 pending", () => {
  const initial = refresh({ source: snapshot(), now: baseNow })
  const sent = tap({ source: snapshot(), storage: initial.storage }, "on_lamp-1", baseNow + 1)
  const failed = action({ source: snapshot({ receipt: { ref: "r2", state: "error", message: "失败" } }),
    storage: { ...sent.storage, ref: "r2" }, now: baseNow + 2,
    action: { id: "", lastWrite: { status: 503, body: { message: "失败" } } } })
  assert.equal(failed.storage.pending, undefined)
  const expired = refresh({ source: snapshot(), storage: { ...sent.storage,
    pending: { ...sent.storage.pending, expires: baseNow - 1 } }, now: baseNow + 10 })
  assert.equal(expired.storage.pending, undefined)
})

run("unconfirmed 回执解除 pending 并还原实际读数", () => {
  const initial = refresh({ source: snapshot(), now: baseNow })
  const sent = tap({ source: snapshot(), storage: initial.storage }, "on_lamp-1", baseNow + 1)
  const accepted = action({ source: snapshot(), storage: sent.storage, now: baseNow + 2,
    action: { id: "", lastWrite: { status: 202, body: { ref: "r4" } } } })
  const uncertain = refresh({ source: snapshot({ receipt: { ref: "r4", state: "unconfirmed" } }),
    storage: copy(accepted.storage), now: baseNow + 3 })
  assert.equal(uncertain.storage.pending, undefined)
  assert.ok(uncertain.canvas.nodes.some((node) => node.text === "已关闭"))
})

run("error 回执解除 pending", () => {
  const initial = refresh({ source: snapshot(), now: baseNow })
  const sent = tap({ source: snapshot(), storage: initial.storage }, "on_lamp-1", baseNow + 1)
  const accepted = action({ source: snapshot(), storage: sent.storage, now: baseNow + 2,
    action: { id: "", lastWrite: { status: 202, body: { ref: "r5" } } } })
  const failed = refresh({ source: snapshot({ receipt: { ref: "r5", state: "error" } }),
    storage: copy(accepted.storage), now: baseNow + 4 })
  assert.equal(failed.storage.pending, undefined)
})

run("pending 阻止重复点击，场景提交前先确认且仅写一次", () => {
  const pendingSource = snapshot({ receipt: { ref: "busy", state: "pending", message: "正在发送" } })
  const initial = refresh({ source: pendingSource, now: baseNow })
  assert.equal(hit(initial, "on_lamp-1"), false)
  let out = tap({ source: pendingSource, storage: initial.storage }, "scenes", baseNow + 1)
  assert.equal(hit(out, "scene_scene-1"), true)
  out = tap({ source: pendingSource, storage: out.storage }, "scene_scene-1", baseNow + 2)
  assert.equal(out.request, undefined)
  assert.equal(hit(out, "run"), false)

  out = tap({ source: snapshot(), storage: initial.storage }, "scenes", baseNow + 3)
  out = tap({ source: snapshot(), storage: out.storage }, "scene_scene-1", baseNow + 4)
  assert.equal(out.request, undefined)
  assert.equal(out.storage.view, "confirm")
  const confirmed = tap({ source: snapshot(), storage: out.storage }, "run", baseNow + 5)
  assert.equal(confirmed.request?.body?.op, "scene")
  assert.equal(confirmed.request?.body?.confirm, true)
  const second = tap({ source: pendingSource, storage: confirmed.storage }, "run", baseNow + 6)
  assert.equal(second.request, undefined)
})

run("高风险暖气属性需二次确认", () => {
  let out = refresh({ source: snapshot(), now: baseNow })
  out = tap({ source: snapshot(), storage: out.storage }, "dev_heater-1", baseNow + 1)
  assert.equal(hit(out, "attr_heat"), true)
  out = tap({ source: snapshot(), storage: out.storage }, "attr_heat", baseNow + 2)
  assert.equal(out.storage.view, "edit")
  assert.equal(hit(out, "apply"), true)
  const submitted = tap({ source: snapshot(), storage: out.storage }, "apply", baseNow + 3)
  assert.equal(submitted.request, undefined)
  assert.equal(submitted.storage.view, "writeconfirm")
  assert.equal(hit(submitted, "confirmwrite"), true)
  const confirmed = tap({ source: snapshot(), storage: submitted.storage }, "confirmwrite", baseNow + 4)
  assert.equal(confirmed.request?.body?.confirm, true)
})

run("暖气列表首次点击不直接写入", () => {
  const source = snapshot({ schemas: {
    lamp: [{ id: "on", key: "on", label: "电源", type: "bool", read: true, write: true,
      requiresConfirm: false }],
    heater: [{ id: "on", key: "on", label: "电源", type: "bool", read: true, write: true,
      requiresConfirm: true }],
  }, devices: [
    { id: "lamp-1", home: "h1", name: "客厅灯", room: "客厅", kind: "灯光", online: true,
      schema: "lamp", values: [false], watts: 8, day: 0.2, month: 2 },
    { id: "heater-1", home: "h1", name: "暖气", room: "客厅", kind: "暖气", online: true,
      schema: "heater", values: [false], watts: 1200, day: 5, month: 30 },
  ] })
  const initial = refresh({ source, now: baseNow })
  assert.equal(hit(initial, "on_heater-1"), true)
  let clicked = tap({ source, storage: initial.storage }, "on_heater-1", baseNow + 1)
  assert.equal(clicked.request, undefined)
  assert.equal(clicked.storage.view, "writeconfirm")
  clicked = tap({ source, storage: clicked.storage }, "back", baseNow + 2)
  assert.equal(clicked.storage.view, "list")
  clicked = tap({ source, storage: clicked.storage }, "on_heater-1", baseNow + 3)
  assert.equal(clicked.request, undefined)
  const confirmed = tap({ source, storage: clicked.storage }, "confirmwrite", baseNow + 4)
  assert.equal(confirmed.request?.body?.value, true)
  assert.equal(confirmed.request?.body?.confirm, true)
})

run("常驻统计随快照渲染，提醒仅在新异常产生", () => {
  const clean = snapshot({ devices: [
    { id: "lamp-1", home: "h1", name: "客厅灯", room: "客厅", kind: "灯光", online: true,
      schema: "lamp", values: [false], watts: 8, day: 0.2, month: 2 },
  ] })
  const configured = refresh({ source: clean, now: baseNow,
    settings: { free_mix: "true" }, storage: { boards: { h1: { enabled: true,
      items: [{ key: "online" }, { key: "watts" }], pair: true } } } })
  assert.ok(configured.pinned)
  const offline = snapshot({ devices: [
    { id: "lamp-1", home: "h1", name: "客厅灯", room: "客厅", kind: "灯光", online: false,
      schema: "lamp", values: [false], watts: null, day: null, month: null },
  ] })
  const first = refresh({ source: offline, now: baseNow + 1000,
    storage: { watch: { "lamp-1": { online: true, flags: [] } } } })
  assert.ok(first.notice?.title?.includes("设备离线"))
  const repeated = refresh({ source: offline, now: baseNow + 2000, storage: first.storage })
  assert.equal(repeated.notice, undefined)
})

run("部分快照常驻统计带部分标记且不提醒", () => {
  const partial = snapshot({ complete: false, devices: [
    { id: "lamp-1", home: "h1", name: "客厅灯", room: "客厅", kind: "灯光", online: false,
      schema: "lamp", values: [false], watts: null, day: null, month: null },
  ] })
  const out = refresh({ source: partial, now: baseNow, settings: { free_mix: "true" },
    storage: { watch: { "lamp-1": { online: true, flags: [] } },
      boards: { h1: { enabled: true, items: [{ key: "offline" }], pair: false } } } })
  assert.ok(out.pinned)
  assert.ok(out.canvas.nodes.some((node) => node.text?.includes("部分")))
  assert.equal(out.notice, undefined)
})

run("只写动作在受理前禁止重复，忽略无关回执，匹配 ok 后恢复", () => {
  const data = JSON.parse(snapshot().text)
  data.schemas.heater = [{ id: "start", key: "start", label: "启动", type: "action",
    read: false, write: true, requiresConfirm: true }]
  data.devices[1].values = [null]
  const source = snapshot(data)
  let out = refresh({ source, now: baseNow })
  for (const id of ["dev_heater-1", "attr_start", "apply", "confirmwrite"]) {
    assert.ok(hit(out, id), id)
    out = tap({ source, storage: out.storage }, id, baseNow + 1)
  }
  assert.equal(out.request.body.prop, "start")
  assert.equal(out.request.body.value, null)
  assert.ok(out.pinned.canvas)
  assert.ok(JSON.stringify(out.canvas).includes("等待确认"))
  assert.equal(hit(out, "attr_start"), false)
  out = action({ source, storage: out.storage, now: baseNow + 2,
    action: { lastWrite: { status: 202, body: { ref: "write" } } } })
  for (const ref of ["other", "write"]) {
    out = refresh({ source: snapshot({ ...data, receipt: { ref, state: "ok" } }),
      storage: out.storage, now: baseNow + 3 })
    assert.equal(hit(out, "attr_start"), ref === "write")
  }
})

run("指定设备常驻卡片在 202 前等待，失败后显示原始关闭读数", () => {
  const settings = { free_mix: "false", pin: "device" }
  const source = snapshot()
  const out = tap({ source, settings, storage: { pin: "lamp-1" } }, "on_lamp-1", baseNow)
  assert.equal(out.pinned.value, "等待确认")
  assert.equal(hit(out, "off_lamp-1"), false)
  const failed = action({ source, settings, storage: out.storage, now: baseNow + 1,
    action: { lastWrite: { status: 503 } } })
  assert.equal(failed.pinned.value, "已关闭")
  assert.ok(hit(failed, "on_lamp-1"))
})

run("快速回读只更新已核对的属性，下份快照接管显示", () => {
  const source = snapshot()
  const sent = tap({source}, "on_lamp-1", baseNow)
  assert.equal(sent.request.body.fastReadback, true)
  const body = {ref:"fast", account:"synthetic", id:"lamp-1", prop:"on", actual:true,
    state:"confirmed", snapshotId:"new"}
  const reply = patch => action({source, storage:structuredClone(sent.storage), now:baseNow+100,
    action:{id:"on_lamp-1", lastWrite:{status:202, body:{...body, ...patch}}}})
  for (const bad of [{actual:false},{id:"other"},{account:"other"},{prop:"other"},{snapshotId:"snapshot-old"}]) {
    const out = reply(bad)
    assert.ok(out.storage.pending)
    assert.equal(hit(out,"off_lamp-1"),false)
  }
  const ok = reply({})
  assert.equal(ok.storage.pending,undefined)
  assert.ok(hit(ok,"off_lamp-1"))
  assert.equal(ok.request,undefined)
  const next = refresh({source:snapshot({snapshotId:"later"}), storage:ok.storage, now:baseNow+200})
  assert.equal(next.storage.readback,undefined)
  assert.ok(hit(next,"on_lamp-1"))
})

run("常驻保留其他指标，状态刷新不重发指令，快捷入口返回设备页", () => {
  const source = snapshot()
  const initial = refresh({source, now:baseNow})
  assert.ok(hit(initial,"island"))
  const board = tap({source,storage:initial.storage},"island",baseNow+1)
  assert.equal(board.storage.view,"pinhelp")
  const back = tap({source,storage:board.storage},"back",baseNow+2)
  assert.equal(back.storage.view,"list")
  const sent = tap({source,storage:back.storage},"on_lamp-1",baseNow+3)
  assert.ok(hit(sent,"readstate"))
  assert.equal(JSON.stringify(sent.pinned),JSON.stringify(initial.pinned))
  const check = tap({source,storage:sent.storage},"readstate",baseNow+4)
  assert.equal(check.request,undefined)
  assert.ok(check.storage.pending)
})

run("常驻不重复部分数据，侧边保留名称，只有汇总带星号", () => {
  const source = snapshot({complete:false})
  const input = {source,now:baseNow,supports_pinned_side_canvas:true}
  const render = item => refresh({...input,storage:{boards:{h1:{items:[item],pair:false}}}}).pinned
  const aggregate = render({key:"online"})
  assert.ok(JSON.stringify(aggregate).includes("台*"))
  assert.equal(aggregate.side_canvas.nodes[0].text,"在线")
  const single = render({device:"lamp-1",key:"on",label:"客厅灯"})
  assert.equal(single.side_canvas.nodes[0].text,"客厅灯")
  assert.equal(single.side_canvas.nodes[1].text,"已关闭")
  for (const pin of ["total","air","power","device"]) {
    const result = refresh({...input,settings:{free_mix:"false",pin},storage:{pin:"lamp-1"}})
    assert.equal(result.pinned.value.includes("*"),["total","power"].includes(pin))
    assert.ok(!JSON.stringify(result.pinned).includes("部分"))
  }
  assert.ok(!JSON.stringify([aggregate,single]).includes("部分"))
})

if (process.exitCode) process.exit(process.exitCode)
process.stdout.write(`main.js: ${mainPath}\n`)
